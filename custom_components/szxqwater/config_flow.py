"""Configure an online water account through the Home Assistant UI."""

from collections.abc import Mapping
from hashlib import sha256
from typing import Any

import voluptuous as vol
from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import remember_client
from .api import InvalidAuth, NoHousehold, RateLimited, WaterClient, WaterError
from .const import DOMAIN

_PASSWORD = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
)
_LOGIN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): _PASSWORD,
    }
)
_PASSWORD_SCHEMA = vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD})


class WaterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add one account with all its linked water meters."""

    VERSION = 1

    async def _validate(self, username: str, password: str) -> dict[str, str]:
        """Check credentials without ever returning the provider's raw error."""
        if not username or not password:
            return {"base": "invalid_auth"}
        try:
            client = WaterClient(async_get_clientsession(self.hass), username, password)
            await client.async_validate()
        except InvalidAuth:
            return {"base": "invalid_auth"}
        except NoHousehold:
            return {"base": "no_household"}
        except RateLimited:
            return {"base": "rate_limited"}
        except (WaterError, ClientError, TimeoutError):
            return {"base": "cannot_connect"}
        remember_client(self.hass, username, client)
        return {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate the portal login and prevent duplicate accounts."""
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            if username:
                await self.async_set_unique_id(sha256(username.encode()).hexdigest())
                self._abort_if_unique_id_configured()
            errors = await self._validate(username, password)
            if not errors:
                suffix = username[-4:] if len(username) > 4 else ""
                return self.async_create_entry(
                    title=f"苏州高新区水费 ••••{suffix}",
                    data={CONF_USERNAME: username, CONF_PASSWORD: password},
                )
        return self.async_show_form(
            step_id="user", data_schema=_LOGIN_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication for a rejected password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the current password of this account."""
        return await self._update_password(
            "reauth_confirm", self._get_reauth_entry(), user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user change the saved password before the next refresh."""
        return await self._update_password(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def _update_password(
        self, step_id: str, entry: ConfigEntry, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Keep the original login so an account's history stays attached to it."""
        errors: dict[str, str] = {}
        if user_input is not None:
            password = user_input[CONF_PASSWORD]
            errors = await self._validate(entry.data[CONF_USERNAME], password)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: password}
                )
        return self.async_show_form(
            step_id=step_id,
            data_schema=_PASSWORD_SCHEMA,
            description_placeholders={"name": entry.title},
            errors=errors,
        )
