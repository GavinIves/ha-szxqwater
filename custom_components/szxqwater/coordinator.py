"""Share one daily request cycle across all households on an account."""

import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import InvalidAuth, NoHousehold, RateLimited, WaterClient, WaterError
from .const import DOMAIN, UPDATE_INTERVAL
from .statistics import async_import_bills

_LOGGER = logging.getLogger(__name__)

type WaterConfigEntry = ConfigEntry[WaterCoordinator]
type HouseholdData = dict[str, dict[str, Any]]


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
        self._entry_data = entry.data

    async def _async_update_data(self) -> HouseholdData:
        """Ask the user for a new code only when a session is rejected."""
        try:
            snapshot = await self.client.async_fetch()
            await async_import_bills(self.hass, snapshot)
            return snapshot
        except InvalidAuth:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from None
        except NoHousehold:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="no_household"
            ) from None
        except RateLimited:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
                retry_after=UPDATE_INTERVAL.total_seconds(),
            ) from None
        except (WaterError, ClientError, TimeoutError):
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="update_failed"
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
