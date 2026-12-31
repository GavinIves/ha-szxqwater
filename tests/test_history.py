"""Offline comparison-year tests using real HA private stores."""

import asyncio
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant

from custom_components.szxqwater import api, history, parse

CUSTOMER = "private-customer-0012"
ENTRY = "history-example"
TOKEN = "opaque-private-token"


def bills(*values):
    """Synthetic water portal response containing non-exportable fields."""
    return {
        "S_HM": "secret-name",
        "S_ZhangDanXX": [
            {
                "I_ZhangWuNY": period,
                "N_JE": amount,
                "I_SL": usage,
                "I_FeeID": "secret-fee-id",
            }
            for period, amount, usage in values
        ],
    }


async def poll(*regular):
    """Use the real annual-window and household-key code. No HTTP session."""
    client = api.WaterClient(
        None, "synthetic-mobile", token=TOKEN, username="login", login_digest="digest"
    )
    accounts = [{"CustomerNO": customer} for customer, _ in regular]
    client._request = AsyncMock(side_effect=[accounts, *(data for _, data in regular)])
    with patch.object(api, "datetime") as clock:
        clock.now.return_value = datetime(2027, 1, 1, tzinfo=parse.CHINA)
        snapshot = await client.async_fetch()
    client._request.reset_mock(side_effect=True)
    return client, snapshot


class HistoryTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.hass = HomeAssistant(temp.name)
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        self.normal = (CUSTOMER, bills((202612, 30, 8)))

    async def test_year_boundary_aggregation_and_privacy(self):
        client, snapshot = await poll(self.normal)
        ((key, row),) = snapshot.items()
        before = deepcopy(row)
        ha = {"period": "2025-11", "amount": 6.5, "usage": 0}
        row["comparison_bills"] = [ha]
        client._request.return_value = bills(
            (202512, "1.10", 1),
            (202512, "2.20", 4),
            (202511, 999, 888),
            (202510, 4.5, None),
            (202610, 9, 9),
        )
        await client.async_backfill(self.hass, ENTRY, snapshot)
        client._request.assert_awaited_once_with(
            api._BILLS,
            params={"UserNo": CUSTOMER, "starTime": "202501", "endTime": "202512"},
        )
        expected = [
            {"period": "2025-12", "amount": 3.3, "usage": 5},
            ha,
            {"period": "2025-10", "amount": 4.5, "usage": None},
        ]
        self.assertEqual(row, {**before, "comparison_bills": expected})
        saved = await history._store(self.hass, ENTRY).async_load()
        self.assertEqual(set(saved), {f"{key}:2025"})
        for record in saved[f"{key}:2025"]:
            self.assertEqual(set(record), {"period", "amount", "usage"})
        for value in (CUSTOMER, TOKEN, "secret-", "synthetic-mobile"):
            self.assertNotIn(value, str(saved))
            self.assertNotIn(value, str(snapshot))
        # A new client must use persisted data and still honor HA corrections.
        fresh, again = await poll(self.normal)
        again[key]["comparison_bills"] = [ha]
        await fresh.async_backfill(self.hass, ENTRY, again)
        fresh._request.assert_not_called()
        self.assertEqual(again[key]["comparison_bills"], expected)
        await history.async_remove_history(self.hass, ENTRY)
        self.assertIsNone(await history._store(self.hass, ENTRY).async_load())

    async def test_only_missing_matching_month_needs_a_query(self):
        client, snapshot = await poll(
            ("empty", bills()),
            ("has-ha", bills((202612, 1, 3))),
            ("has-portal", bills((202612, 1, 2), (202512, 3, 4))),
            ("other-month", bills((202701, 1, 2), (202612, 3, 4))),
        )
        empty, ha, portal, partial = snapshot.values()
        ha["comparison_bills"] = [{"period": "2025-12", "amount": 0, "usage": 0}]
        client._request.return_value = bills((202601, 1, 1), (202612, 9, 9))
        await client.async_backfill(self.hass, ENTRY, snapshot)
        client._request.assert_awaited_once_with(
            api._BILLS,
            params={"UserNo": "other-month", "starTime": "202601", "endTime": "202612"},
        )
        self.assertEqual(empty["bills"], [])
        self.assertEqual(ha["comparison_bills"][0]["amount"], 0)
        self.assertEqual(portal["comparison_bills"][0]["amount"], 3)
        self.assertEqual(
            partial["comparison_bills"],
            [
                {"period": "2026-12", "amount": 3, "usage": 4},
                {"period": "2026-01", "amount": 1, "usage": 1},
            ],
        )

    async def test_preserve_all_ha_months_without_double_counting(self):
        client, snapshot = await poll(
            (CUSTOMER, bills((202701, 3, 4), (202612, 1, 1), (202612, 2, 2)))
        )
        row = next(iter(snapshot.values()))
        retained = [
            {"period": "2026-12", "amount": 3, "usage": 3},
            {"period": "2026-06", "amount": 10, "usage": 6},
            {"period": "2025-07", "amount": 20, "usage": 7},
        ]
        row["comparison_bills"] = [*retained, *retained]
        client._request.return_value = bills(
            (202601, 1, 1), (202601, 2, 4), (202606, 100, 100)
        )
        await client.async_backfill(self.hass, ENTRY, snapshot)
        expected = [
            *retained[:2],
            {"period": "2026-01", "amount": 3, "usage": 5},
            retained[2],
        ]
        self.assertEqual(row["comparison_bills"], expected)
        self.assertEqual(len(row["bills"]), 3)

    async def test_rejection_stops_cycle_and_does_not_login_or_retry(self):
        for index, exc in enumerate(
            (api.RateLimited, api._Expired, api.WaterError, TimeoutError)
        ):
            entry = f"{ENTRY}-{index}"
            client, snapshot = await poll(self.normal, ("another", self.normal[1]))
            client._request.side_effect = exc("secret-error")
            with self.assertLogs(api.__name__, level="WARNING") as log:
                await client.async_backfill(self.hass, entry, snapshot)
            self.assertNotIn("secret-error", str(log.output))
            self.assertEqual(client._request.await_count, 1)
            self.assertEqual(client.session_data["token"], TOKEN)
            self.assertTrue(all(row["bill_amount"] == 30 for row in snapshot.values()))
            fresh, again = await poll(self.normal)
            await fresh.async_backfill(self.hass, entry, again)
            fresh._request.assert_not_called()

    async def test_empty_and_interrupted_reads_are_not_repeated(self):
        for index, outcome in enumerate((bills(), asyncio.CancelledError())):
            entry = f"{ENTRY}-{index}"
            client, snapshot = await poll(self.normal)

            async def check_marker(*args, entry=entry, outcome=outcome, **kwargs):
                stored = await history._store(self.hass, entry).async_load()
                self.assertEqual(list(stored.values()), [[]])
                if isinstance(outcome, asyncio.CancelledError):
                    raise outcome
                return outcome

            client._request.side_effect = check_marker
            if index:
                with self.assertRaises(asyncio.CancelledError):
                    await client.async_backfill(self.hass, entry, snapshot)
            else:
                await client.async_backfill(self.hass, entry, snapshot)
            client._request.assert_awaited_once()
            fresh, again = await poll(self.normal)
            await fresh.async_backfill(self.hass, entry, again)
            fresh._request.assert_not_called()

    async def test_racing_loads_and_new_billing_year(self):
        first, second = await poll(self.normal), await poll(self.normal)
        for client, _ in (first, second):
            client._request.return_value = bills((202512, 4, 1))
        await asyncio.gather(
            *(c.async_backfill(self.hass, ENTRY, s) for c, s in (first, second))
        )
        self.assertEqual(sum(c._request.await_count for c, _ in (first, second)), 1)
        self.assertEqual(first[1], second[1])
        client, snapshot = await poll((CUSTOMER, bills((202701, 1, 3))))
        client._request.return_value = bills((202601, 1, 2))
        await client.async_backfill(self.hass, ENTRY, snapshot)
        self.assertEqual(
            client._request.await_args.kwargs["params"]["starTime"], "202601"
        )
        row = next(iter(snapshot.values()))
        self.assertEqual(
            [item["period"] for item in row["comparison_bills"]],
            ["2026-01", "2025-12"],
        )

    async def test_missing_mapping_or_failed_reservation_skips_http(self):
        client, snapshot = await poll(self.normal)
        no_fetch = api.WaterClient(None, "mock", token=TOKEN)
        no_fetch._request = AsyncMock()
        await no_fetch.async_backfill(self.hass, ENTRY, snapshot)
        no_fetch._request.assert_not_called()
        with (
            patch.object(history.Store, "async_save", return_value=None),
            self.assertLogs(api.__name__, level="WARNING"),
        ):
            await client.async_backfill(self.hass, ENTRY, snapshot)
        client._request.assert_not_called()
