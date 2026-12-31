"""Import sparse, monthly bill totals for the Home Assistant Energy dashboard."""

import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    StatisticsRow,
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.unit_conversion import VolumeConverter
from sqlalchemy.exc import SQLAlchemyError

from .const import DOMAIN
from .parse import CHINA, Record, number, period

_LOGGER = logging.getLogger(__name__)
_SERIES = (
    (
        "water",
        "usage",
        "苏州高新区用水量",
        UnitOfVolume.CUBIC_METERS,
        VolumeConverter.UNIT_CLASS,
    ),
    ("cost", "amount", "苏州高新区水费", "CNY", None),
)


def _monthly(bills: list[Record], field: str, now: datetime) -> dict[datetime, Decimal]:
    """Group by billing month at 00:00 China time, independent of reading date."""
    totals: dict[datetime, Decimal] = {}
    incomplete: set[datetime] = set()
    for bill in bills:
        try:
            start = datetime.fromisoformat(f"{bill.get('period')}-01").replace(
                tzinfo=CHINA
            )
        except ValueError:
            continue
        # The portal can already list next month's bills on the 26th.
        if start.year < 1971 or start > now:
            continue
        if (value := bill.get(field)) is None:
            incomplete.add(start)
            continue
        totals[start] = totals.get(start, Decimal(0)) + Decimal(str(value))
    return {start: value for start, value in totals.items() if start not in incomplete}


def _changes(
    monthly: dict[datetime, Decimal], history: list[StatisticsRow]
) -> list[StatisticData]:
    """Preserve older months and propagate a correction through later sums.

    State is the total for one billing month. Sum runs across calendar years.
    Recorder upserts points by statistic ID and hour. Only queue changed points.
    """
    existing = {datetime.fromtimestamp(row["start"], UTC): row for row in history}
    values = {
        start: Decimal(str(state))
        for start, row in existing.items()
        if (state := row.get("state")) is not None
    }
    values.update(monthly)
    # Anchor the first charge. A backfill before the old baseline carries the
    # new sum through that old zero-delta point without creating a second charge.
    if not existing or min(monthly) < min(existing):
        values[min(monthly) - timedelta(hours=1)] = Decimal(0)

    changes: list[StatisticData] = []
    running = Decimal(0)
    for start, value in sorted(values.items()):
        running += value
        state, total = float(value), float(running)
        old = existing.get(start)
        if old and old.get("state") == state and old.get("sum") == total:
            continue
        changes.append(StatisticData(start=start, state=state, sum=total))
    return changes


def _comparison_bills(
    prefix: str, history: dict[str, list[StatisticsRow]], bills: list[Record]
) -> list[Record]:
    """Pair raw monthly states for one household, excluding hourly anchors."""
    months: dict[str, Record] = {}
    for kind, field, *_ in _SERIES:
        for row in history.get(f"{prefix}_{kind}", []):
            try:
                start = datetime.fromtimestamp(row["start"], CHINA)
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                continue
            # The zero anchor may be one hour before a month starts. A zero
            # at midnight on the first day itself is a legitimate monthly bill.
            if start.day != 1 or start.time() != datetime.min.time():
                continue
            value = number(row.get("state"))
            if value is None:
                continue
            month = start.strftime("%Y-%m")
            bill = months.setdefault(
                month, {"period": month, "usage": None, "amount": None}
            )
            bill[field] = value

    if not months:
        return []
    # This month's source data may be newer than the last Recorder write.
    latest = max(months)
    for bill in bills:
        latest = max(latest, period(bill.get("period")) or "")
    first_year = int(latest[:4]) - 2
    return [
        months[month]
        for month in sorted(months, reverse=True)
        if int(month[:4]) >= first_year
    ]


async def async_import_bills(hass: HomeAssistant, snapshot: dict[str, Record]) -> None:
    """Import only this integration's water and cost series when Recorder is on."""
    for household in snapshot.values():
        household["comparison_bills"] = []
    if not snapshot or "recorder" not in hass.config.components:
        return
    now = datetime.now(UTC)
    pending: dict[str, tuple[StatisticMetaData, dict[datetime, Decimal]]] = {}
    prefixes = {key: f"{DOMAIN}:{key[:16]}" for key in snapshot}
    counts = Counter(prefixes.values())
    requested: set[str] = set()
    for key, household in snapshot.items():
        # The client supplies a login-scoped digest and an already masked label.
        suffix = household["label"].rsplit(" ", 1)[-1]
        for kind, field, name, unit, unit_class in _SERIES:
            # Prior usage or cost can exist even if the portal omitted it today.
            stat_id = f"{prefixes[key]}_{kind}"
            requested.add(stat_id)
            if not (monthly := _monthly(household["bills"], field, now)):
                continue
            pending[stat_id] = (
                StatisticMetaData(
                    statistic_id=stat_id,
                    source=DOMAIN,
                    name=f"{name} {suffix}",
                    unit_of_measurement=unit,
                    unit_class=unit_class,
                    mean_type=StatisticMeanType.NONE,
                    has_sum=True,
                ),
                monthly,
            )
    try:
        # Each series holds about 12 rows per year. Read only these IDs, in one
        # Recorder executor job, to keep corrections independent of query windows.
        history = await get_instance(hass).async_add_executor_job(
            statistics_during_period,
            hass,
            datetime(1970, 1, 1, tzinfo=UTC),
            None,
            requested,
            "hour",
            None,
            {"state", "sum"},
        )
        for key, household in snapshot.items():
            prefix = prefixes[key]
            if counts[prefix] == 1:
                household["comparison_bills"] = _comparison_bills(
                    prefix, history, household["bills"]
                )
        # Keep comparison data read-only. The write set was built exclusively
        # from portal bills before any historical states were loaded.
        for stat_id, (metadata, monthly) in pending.items():
            if changes := _changes(monthly, history.get(stat_id, [])):
                async_add_external_statistics(hass, metadata, changes)
    except (
        HomeAssistantError,
        RuntimeError,
        SQLAlchemyError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ArithmeticError,
    ) as err:
        # Recorder downtime must not invalidate a successful portal poll.
        _LOGGER.warning(
            "Water bill statistics import failed (%s), retrying on next refresh",
            type(err).__name__,
        )
