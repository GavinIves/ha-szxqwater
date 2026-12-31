"""Verify monthly imports against an isolated Home Assistant SQLite recorder."""

import tempfile
import unittest
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from homeassistant import bootstrap, config_entries, loader
from homeassistant.components.energy import validate
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    get_metadata,
    statistics_during_period,
)
from homeassistant.components.recorder.tasks import SynchronizeTask
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import async_initialize_recorder
from homeassistant.setup import async_setup_component

from custom_components.szxqwater import statistics as stats
from custom_components.szxqwater.parse import CHINA

KEY = "a" * 64
WATER = f"szxqwater:{KEY[:16]}_water"
COST = f"szxqwater:{KEY[:16]}_cost"


class BillStatisticsTest(unittest.IsolatedAsyncioTestCase):
    """Exercise the same APIs as a running HA instance, using fictional bills."""

    def test_monthly_grouping_and_future_periods(self):
        now = datetime(2024, 12, 31, 15, 59, tzinfo=UTC)
        bills = [
            {"period": "2024-10", "amount": 0},
            {"period": "2024-11", "amount": None},
            {"period": "2024-11", "amount": 7},
            {"period": "2024-12", "amount": 0.1},
            {"period": "2024-12", "amount": 0.2},
            {"period": "2025-01", "amount": 19},
        ]
        self.assertEqual(
            stats._monthly(bills, "amount", now),
            {
                datetime(2024, 10, 1, tzinfo=CHINA): Decimal(0),
                datetime(2024, 12, 1, tzinfo=CHINA): Decimal("0.3"),
            },
        )

    async def test_recorder_and_energy(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            hass = HomeAssistant(str(Path(folder).resolve()))
            try:
                await self._exercise(hass)
            finally:
                await hass.async_stop(force=True)

    async def _exercise(self, hass):
        loader.async_setup(hass)
        hass.config.skip_pip = True
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        self.assertTrue(await bootstrap.async_load_base_functionality(hass))
        await hass.config.async_set_time_zone("Asia/Shanghai")
        hass.config.currency = "CNY"
        initial = [
            {"period": "2023-11", "usage": 4, "amount": 11},
            {"period": "2024-01", "usage": 9, "amount": 25.6},
        ]
        household = {"label": "水费户号 ••••0012", "bills": initial}
        # With Recorder disabled this should be a no-op.
        await stats.async_import_bills(hass, {KEY: household})
        async_initialize_recorder(hass)
        self.assertTrue(
            await async_setup_component(
                hass, "recorder", {"recorder": {"commit_interval": 0}}
            )
        )
        await hass.async_start()
        await hass.async_block_till_done()
        recorder = get_instance(hass)

        async def refresh(bills):
            await stats.async_import_bills(hass, {KEY: {**household, "bills": bills}})
            # Queue an explicit barrier even if Recorder already dequeued the job.
            done = hass.loop.create_future()
            recorder.queue_task(SynchronizeTask(done))
            await done

        async def read(period="hour"):
            return await recorder.async_add_executor_job(
                statistics_during_period,
                hass,
                datetime(2023, 1, 1, tzinfo=UTC),
                None,
                {WATER, COST},
                period,
                None,
                {"state", "sum", "change"},
            )

        await refresh(initial)
        meta = await recorder.async_add_executor_job(get_metadata, hass)
        self.assertEqual(set(meta), {WATER, COST})
        self.assertIn(
            meta[WATER][1]["unit_of_measurement"], validate.WATER_USAGE_UNITS["water"]
        )
        self.assertEqual(meta[COST][1]["unit_of_measurement"], "CNY")
        issues = validate.ValidationIssues()
        tasks = []
        validate._validate_water_source(
            hass,
            {"stat_energy_from": WATER, "stat_cost": COST},
            meta,
            set(),
            issues,
            tasks,
        )
        for task in tasks:
            task()
        self.assertFalse(issues.issues)
        self.assertEqual([r["change"] for r in (await read())[WATER]], [0, 4, 9])
        with patch.object(stats, "async_add_external_statistics") as enqueue:
            await refresh(initial)
            enqueue.assert_not_called()

        # Correct an older bill. Keep a more recent bill outside the new window.
        await refresh([{"period": "2023-11", "usage": 5, "amount": 12.1}])
        monthly = await read("month")
        self.assertEqual([r["sum"] for r in monthly[WATER]], [0, 5, 14])
        self.assertAlmostEqual(monthly[COST][-1]["change"], 25.6)
        self.assertAlmostEqual(monthly[COST][-1]["sum"], 37.7)
        self.assertEqual(
            datetime.fromtimestamp(monthly[WATER][-1]["start"], CHINA),
            datetime(2024, 1, 1, tzinfo=CHINA),
        )
        # Earlier backfills must carry the sum through the old zero baseline.
        await refresh([{"period": "2023-08", "usage": 2, "amount": None}])
        rows = await read()
        self.assertEqual([r["change"] for r in rows[WATER]], [0, 2, 0, 5, 9])
        self.assertEqual(len(rows[COST]), 3)
