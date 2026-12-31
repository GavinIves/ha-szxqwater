"""One optional previous-year lookup per account, household and billing year."""

import asyncio
from collections.abc import Awaitable, Callable
from decimal import Decimal

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import parse
from .const import DOMAIN
from .parse import Record

_LOCKS = f"{DOMAIN}_history_locks"
type Months = dict[str, Record]


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, list[Record]]]:
    return Store(
        hass, 1, f"{DOMAIN}.history.{entry_id}", private=True, atomic_writes=True
    )


def _lock(hass: HomeAssistant, entry_id: str) -> asyncio.Lock:
    return hass.data.setdefault(_LOCKS, {}).setdefault(entry_id, asyncio.Lock())


async def async_remove_history(hass: HomeAssistant, entry_id: str) -> None:
    """Erase comparison data when its config entry is explicitly removed."""
    async with _lock(hass, entry_id):
        await _store(hass, entry_id).async_remove()
        hass.data[_LOCKS].pop(entry_id, None)


def _monthly(rows: list[Record], year: int) -> Months:
    """Sum same-month bills without counting an unknown charge as zero."""
    groups: dict[str, list[Record]] = {}
    for row in rows:
        if (
            isinstance(row, dict)
            and (period := parse.period(row.get("period")))
            and period.startswith(f"{year}-")
        ):
            groups.setdefault(period, []).append(row)
    result = {}
    for period, bills in groups.items():
        item: Record = {"period": period}
        for field in ("amount", "usage"):
            values = [parse.number(bill.get(field)) for bill in bills]
            item[field] = (
                None if None in values else float(sum(Decimal(str(v)) for v in values))
            )
        if item["amount"] is not None or item["usage"] is not None:
            result[period] = item
    return result


def _merge(household: Record, year: int, months: Months) -> Months:
    """Prefer existing HA figures, then this poll's bills, then older data."""
    # Only portal bills are itemized. HA already supplies monthly aggregates
    # across the full comparison window, including years outside this lookup.
    for row in (
        *_monthly(household["bills"], year).values(),
        *household.get("comparison_bills", []),
    ):
        if not isinstance(row, dict) or not (period := parse.period(row.get("period"))):
            continue
        current = {
            "period": period,
            "amount": None,
            "usage": None,
            **months.get(period, {}),
        }
        for field in ("amount", "usage"):
            if (value := parse.number(row.get(field))) is not None:
                current[field] = value
                months[period] = current
    household["comparison_bills"] = [
        months[key] for key in sorted(months, reverse=True)
    ]
    return months


async def async_complete(
    hass: HomeAssistant,
    entry_id: str,
    snapshot: dict[str, Record],
    customers: dict[str, str],
    read_year: Callable[[str, int], Awaitable[list[Record]]],
) -> None:
    """Merge cached data for all households before attempting any optional reads."""
    async with _lock(hass, entry_id):
        store = _store(hass, entry_id)
        saved = await store.async_load()
        if saved is None:
            saved = {}
        if not isinstance(saved, dict):
            raise TypeError
        pending = []
        for key, household in snapshot.items():
            latest = parse.period(household.get("bill_period"))
            if key not in customers or not latest or int(latest[:4]) < 1972:
                continue
            year = int(latest[:4]) - 1
            slot = f"{key}:{year}"
            # At year rollover, a rolling chart can still need the previous
            # backfill. Reuse it locally without requesting any earlier year.
            cached = _monthly(saved.get(f"{key}:{year - 1}", []), year - 1)
            cached.update(_monthly(saved.get(slot, []), year))
            months = _merge(household, year, cached)
            if slot not in saved and f"{year}-{latest[-2:]}" not in months:
                pending.append((key, year, slot))

        for key, year, slot in pending:
            # The empty list is also a durable attempted marker. Store can report
            # an I/O error without raising, so check the write before any GET.
            saved = {**saved, slot: []}
            await store.async_save(saved)
            if await store.async_load() != saved:
                raise OSError
            rows = await read_year(customers[key], year)
            monthly = _monthly(rows, year)
            if monthly:
                saved = {**saved, slot: list(monthly.values())}
                await store.async_save(saved)
                _merge(snapshot[key], year, monthly)
