"""Share one daily request cycle across all households on an account."""

import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import InvalidAuth, NoHousehold, RateLimited, WaterClient, WaterError
from .const import DOMAIN, UPDATE_INTERVAL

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

    async def _async_update_data(self) -> HouseholdData:
        """Ask the user for a new code only when a session is rejected."""
        try:
            entry = self.config_entry
            if entry is not None:
                # The portal currently returns 404 for these optional endpoints.
                enabled = {
                    item.translation_key
                    for item in er.async_entries_for_config_entry(
                        er.async_get(self.hass), entry.entry_id
                    )
                    if not item.disabled and item.translation_key
                }
                self.client.read_meter = bool(
                    enabled
                    & {"latest_reading", "reading_time", "daily_usage", "reading_day"}
                )
                self.client.read_tiers = any(
                    key.startswith(("tier_1_", "tier_2_", "tier_3_"))
                    and key.endswith(("_usage", "_amount", "_price"))
                    for key in enabled
                )
            result = await self.client.async_fetch()
            session = self.client.session_data
            if entry is not None and session["token"] != entry.data["token"]:
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, **session}
                )
            return result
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
