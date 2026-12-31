"""Set up Suzhou New District Water from a Home Assistant config entry."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import WaterClient
from .const import DOMAIN
from .coordinator import WaterConfigEntry, WaterCoordinator

PLATFORMS = (Platform.SENSOR,)


@callback
def remember_client(hass: HomeAssistant, username: str, client: WaterClient) -> None:
    """Use the validated client once to avoid a duplicate household lookup."""
    pending = hass.data.setdefault(DOMAIN, {})
    pending[username] = client

    def expire() -> None:
        if pending.get(username) is client:
            pending.pop(username)

    hass.loop.call_later(60, expire)


async def async_setup_entry(hass: HomeAssistant, entry: WaterConfigEntry) -> bool:
    """Authenticate and load all households before creating sensors."""
    phone = entry.data.get("phone")
    token = entry.data.get("token")
    if not phone or not token:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="invalid_auth"
        )
    client = hass.data.get(DOMAIN, {}).pop(phone, None)
    if client is None:
        client = WaterClient(
            async_get_clientsession(hass),
            phone,
            token=token,
            session_started=entry.data.get("session_started"),
            username=entry.data.get("username"),
            login_digest=entry.data.get("login_digest"),
        )
    coordinator = WaterCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WaterConfigEntry) -> bool:
    """Unload sensors and detach their coordinator listeners."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
