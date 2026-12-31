"""Set up Suzhou New District Water from a Home Assistant config entry."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import VALIDATION_TTL, WaterClient, valid_phone, valid_token
from .const import DOMAIN
from .coordinator import WaterConfigEntry, WaterCoordinator
from .history import async_remove_history
from .polling import PollWindow

PLATFORMS = (Platform.SENSOR,)


@callback
def remember_client(hass: HomeAssistant, phone: str, client: WaterClient) -> None:
    """Use the validated client once to avoid a duplicate household lookup."""
    pending = hass.data.setdefault(DOMAIN, {})
    pending[phone] = client

    def expire() -> None:
        if pending.get(phone) is client:
            pending.pop(phone)

    hass.loop.call_later(VALIDATION_TTL, expire)


async def async_setup_entry(hass: HomeAssistant, entry: WaterConfigEntry) -> bool:
    """Authenticate and load all households before creating sensors."""
    phone = entry.data.get("phone")
    token = entry.data.get("token")
    if not valid_phone(phone) or not valid_token(token):
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="invalid_auth"
        )
    client = hass.data.get(DOMAIN, {}).pop(phone, None)
    # A second flow can replace a pending client before the entry reloads.
    if client is None or {"phone": phone, **client.session_data} != entry.data:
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


async def async_remove_entry(hass: HomeAssistant, entry: WaterConfigEntry) -> None:
    """Forget the local polling budget and bill snapshot on explicit removal."""
    await PollWindow(hass, entry.entry_id).async_remove()
    await async_remove_history(hass, entry.entry_id)
