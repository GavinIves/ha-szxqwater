"""Exercise the persistent poll budget with real HA stores and no network."""

import asyncio
import tempfile
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.szxqwater import polling
from custom_components.szxqwater.api import InvalidAuth

STAMP = datetime(2026, 9, 1, 0, 0, tzinfo=UTC)
SNAPSHOT = {
    "example": {
        "label": "Water ••••1234",
        "bills": [{"date": "2026-08-01", "usage": 0.0}],
        "bill_date": date(2026, 8, 1),
        "last_update": STAMP,
        "session_started": None,
    }
}


class PollWindowTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.hass = HomeAssistant(str(Path(tmp.name).resolve()))
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        self.now = self.enterContext(patch.object(polling, "time", return_value=100.0))
        self.window = polling.PollWindow(self.hass, "first")

    async def test_races_accounts_and_removal(self):
        calls = []

        async def query(entry):
            window = polling.PollWindow(self.hass, entry)
            async with window.lock:
                _, cached = await window.async_begin(None)
                if cached is None:
                    calls.append(entry)
                    await asyncio.sleep(0)
                    await window.async_finish(snapshot=SNAPSHOT)
                    return SNAPSHOT
                return cached

        results = await asyncio.gather(
            query("first"), query("first"), query("second"), query("second")
        )
        self.assertCountEqual(calls, ["first", "second"])
        self.assertEqual(results, [SNAPSHOT] * 4)
        self.now.return_value += 86399.75
        self.assertEqual(await self.window.async_begin(None), (0.25, SNAPSHOT))
        await self.window.async_remove()
        self.assertIsNone(await self.window._store.async_load())
        self.assertEqual(await query("second"), SNAPSHOT)
        self.assertEqual(len(calls), 2)

    async def test_lost_or_failed_write_prevents_query(self):
        for failure in (None, OSError()):
            with (
                patch.object(self.window._store, "async_save", side_effect=failure),
                self.assertRaises(UpdateFailed) as exc,
            ):
                await self.window.async_begin(None)
            self.assertEqual(exc.exception.translation_key, "poll_storage")
            self.assertEqual(exc.exception.retry_after, 86400)

    async def test_bad_cache_cannot_bypass_reservation(self):
        await self.window.async_begin(None)
        await self.window.async_finish(
            snapshot={"example": {**SNAPSHOT["example"], "bill_date": "?"}}
        )
        self.now.return_value += 3600
        with self.assertRaises(UpdateFailed) as exc:
            await self.window.async_begin(None)
        self.assertEqual(exc.exception.translation_key, "poll_pending")
        self.assertEqual(exc.exception.retry_after, 82800)
        self.now.return_value += 82800
        self.assertEqual(await self.window.async_begin(None), (86400, None))

    async def test_reauth_does_not_replay_failed_read(self):
        await self.window.async_begin("previous")
        await self.window.async_finish(reauth="previous")
        with self.assertRaises(InvalidAuth):
            await polling.PollWindow(self.hass, "first").async_begin("previous")
        with self.assertRaises(UpdateFailed) as exc:
            await self.window.async_begin("fresh")
        self.assertEqual(exc.exception.retry_after, 86400)
