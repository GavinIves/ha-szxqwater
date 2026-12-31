"""Reserve each account's daily bill query on disk before contacting the portal."""

import asyncio
import logging
from datetime import date, datetime
from math import isfinite
from time import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import UpdateFailed

from .api import InvalidAuth
from .const import DOMAIN, UPDATE_INTERVAL
from .parse import Record

type HouseholdData = dict[str, Record]
_LOGGER = logging.getLogger(__name__)
_LOCKS = f"{DOMAIN}_poll_locks"
_DAY = UPDATE_INTERVAL.total_seconds()


def _restore(raw: Any) -> HouseholdData:
    """Only the top-level sensor dates are typed. History dates stay strings."""
    if not isinstance(raw, dict) or not raw:
        raise ValueError
    result = {}
    for key, values in raw.items():
        if not isinstance(values, dict) or not isinstance(values.get("label"), str):
            raise TypeError
        row = values.copy()
        if not isinstance(row.get("bills"), list):
            raise TypeError
        if row.get("bill_date") is not None:
            row["bill_date"] = date.fromisoformat(row["bill_date"])
        for name in ("last_update", "session_started"):
            if name == "session_started" and row.get(name) is None:
                continue
            stamp = datetime.fromisoformat(row[name])
            if stamp.tzinfo is None:
                raise ValueError
            row[name] = stamp
        result[key] = row
    return result


class PollWindow:
    """Keep a single reservation and, on success, its sanitized sensor values."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store = Store[dict[str, Any]](
            hass, 1, f"{DOMAIN}.poll.{entry_id}", private=True, atomic_writes=True
        )
        # A reloaded coordinator can overlap a request from its predecessor.
        self._locks = hass.data.setdefault(_LOCKS, {})
        self._entry_id = entry_id
        self.lock = self._locks.setdefault(entry_id, asyncio.Lock())
        self._deadline = 0.0

    async def async_begin(
        self, session_started: str | None
    ) -> tuple[float, HouseholdData | None]:
        """Return the remaining delay and cache, or reserve a new cycle."""
        try:
            record = await self._store.async_load()
            now = time()
            if record is not None:
                deadline = record["next_poll"]
                if not isinstance(deadline, (int, float)) or not isfinite(deadline):
                    raise ValueError
                if (remaining := deadline - now) > 0:
                    if "reauth" in record and record["reauth"] == session_started:
                        raise InvalidAuth
                    remaining = min(remaining, _DAY)
                    try:
                        return remaining, _restore(record.get("snapshot"))
                    except (KeyError, TypeError, ValueError, OverflowError):
                        # Includes an interrupted cycle and a failed first setup.
                        raise UpdateFailed(
                            translation_domain=DOMAIN,
                            translation_key="poll_pending",
                            retry_after=remaining,
                        ) from None

            self._deadline = now + _DAY
            reservation = {"next_poll": self._deadline}
            await self._store.async_save(reservation)
            # Store can log a disk error without raising it. Fail closed.
            if await self._store.async_load() != reservation:
                raise OSError
        except UpdateFailed:
            raise
        except (
            HomeAssistantError,
            OSError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
        ):
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="poll_storage",
                retry_after=_DAY,
            ) from None
        return _DAY, None

    async def async_finish(self, **payload: Any) -> None:
        """Preserve the reservation even if the optional result cannot be saved."""
        try:
            await self._store.async_save({"next_poll": self._deadline, **payload})
        except (HomeAssistantError, OSError, TypeError, ValueError):
            _LOGGER.warning("Could not cache the water query result")

    async def async_remove(self) -> None:
        """Clear local bill data when its configuration entry is deleted."""
        async with self.lock:
            await self._store.async_remove()
            self._locks.pop(self._entry_id, None)
