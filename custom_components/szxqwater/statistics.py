"""Import sparse, monthly bill totals for the Home Assistant Energy dashboard."""

import logging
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
from .parse import CHINA, Record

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


async def async_import_bills(hass: HomeAssistant, snapshot: dict[str, Record]) -> None:
    """Import only this integration's water and cost series when Recorder is on."""
    if "recorder" not in hass.config.components:
        return
    now = datetime.now(UTC)
    pending: dict[str, tuple[StatisticMetaData, dict[datetime, Decimal]]] = {}
    for key, household in snapshot.items():
        # The client supplies a login-scoped digest and an already masked label.
        suffix = household["label"].rsplit(" ", 1)[-1]
        for kind, field, name, unit, unit_class in _SERIES:
            if not (monthly := _monthly(household["bills"], field, now)):
                continue
            stat_id = f"{DOMAIN}:{key[:16]}_{kind}"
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
    if not pending:
        return

    try:
        # Each series holds about 12 rows per year. Read only these IDs, in one
        # Recorder executor job, to keep corrections independent of query windows.
        history = await get_instance(hass).async_add_executor_job(
            statistics_during_period,
            hass,
            datetime(1970, 1, 1, tzinfo=UTC),
            None,
            set(pending),
            "hour",
            None,
            {"state", "sum"},
        )
        for stat_id, (metadata, monthly) in pending.items():
            if changes := _changes(monthly, history.get(stat_id, [])):
                async_add_external_statistics(hass, metadata, changes)
    except (
        HomeAssistantError,
        RuntimeError,
        SQLAlchemyError,
        OSError,
        ValueError,
    ) as err:
        # Recorder downtime must not invalidate a successful portal poll.
        _LOGGER.warning(
            "Water bill statistics import failed (%s), retrying on next refresh",
            type(err).__name__,
        )
