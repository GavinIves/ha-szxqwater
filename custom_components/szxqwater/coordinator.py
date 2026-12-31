"""Share one daily request cycle across all households on an account."""

import logging
from datetime import timedelta
from math import ceil

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import InvalidAuth, NoHousehold, RateLimited, WaterClient, WaterError
from .const import DOMAIN, UPDATE_INTERVAL
from .parse import timestamp
from .polling import HouseholdData, PollWindow
from .statistics import async_import_bills

_LOGGER = logging.getLogger(__name__)

type WaterConfigEntry = ConfigEntry[WaterCoordinator]


class WaterCoordinator(DataUpdateCoordinator[HouseholdData]):
    """Fetch a consistent snapshot for every sensor on the account."""

    def __init__(
        self, hass: HomeAssistant, entry: WaterConfigEntry, client: WaterClient
    ) -> None:
        """Keep the same client and its in-memory session between updates."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            always_update=False,
        )
        self.client = client
        self._entry_id = entry.entry_id
        self._entry_data = entry.data
        self._window = PollWindow(hass, entry.entry_id)

    async def _async_update_data(self) -> HouseholdData:
        """Share a persistent budget between setup, timers and manual refreshes."""
        async with self._window.lock:
            try:
                delay, cached = await self._window.async_begin(
                    self._entry_data.get("session_started")
                )
                # HA reschedules after a refresh, including when it used the cache.
                self.update_interval = timedelta(seconds=ceil(delay))
                if cached is not None:
                    started = timestamp(self._entry_data.get("session_started"))
                    for row in cached.values():
                        if row.get("session_started") != started:
                            row.update(session_started=started, session_age_hours=None)
                    return cached
                return await self._async_query()
            except InvalidAuth:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="invalid_auth"
                ) from None

    async def _async_query(self) -> HouseholdData:
        """Perform one reserved query and cache only a complete result."""
        try:
            snapshot = await self.client.async_fetch()
            await async_import_bills(self.hass, snapshot)
            await self.client.async_backfill(self.hass, self._entry_id, snapshot)
            await self._window.async_finish(snapshot=snapshot)
            return snapshot
        except InvalidAuth:
            await self._window.async_finish(
                reauth=self.client.session_data.get("session_started")
            )
            raise
        except NoHousehold:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="no_household",
                retry_after=UPDATE_INTERVAL.total_seconds(),
            ) from None
        except RateLimited:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
                retry_after=UPDATE_INTERVAL.total_seconds(),
            ) from None
        except (WaterError, ClientError, TimeoutError):
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                retry_after=UPDATE_INTERVAL.total_seconds(),
            ) from None
        finally:
            # Login may succeed before a later request fails or gets rate-limited.
            self._save_renewed_session()

    def _save_renewed_session(self) -> None:
        """Persist a new token unless a newer config flow replaced this account."""
        entry = self.config_entry
        if entry is None or entry.data != self._entry_data:
            return
        try:
            session = self.client.session_data
        except InvalidAuth:
            # A missing token must not mask an existing reauthentication error.
            return
        if session["token"] != entry.data.get("token"):
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, **session}
            )
            self._entry_data = entry.data
