"""Sign in to the water portal via SMS from the Home Assistant UI."""

from collections.abc import Mapping
from hashlib import sha256
from time import monotonic
from typing import Any

import voluptuous as vol
from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import remember_client
from .api import (
    InvalidAuth,
    NoHousehold,
    NoUsername,
    RateLimited,
    SMSRejected,
    WaterClient,
    WaterError,
    valid_phone,
)
from .const import DOMAIN

_COOLDOWNS = f"{DOMAIN}_sms_cooldowns"
_SMS_INTERVAL = 60
_PHONE_SCHEMA = vol.Schema(
    {
        vol.Required("phone"): TextSelector(
            TextSelectorConfig(type=TextSelectorType.TEL, autocomplete="tel-national")
        )
    }
)
_PASSWORD = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="off")
)
_FALLBACK_SCHEMA = vol.Schema({vol.Optional(CONF_PASSWORD): _PASSWORD})
_VERIFY_SCHEMA = vol.Schema(
    {
        vol.Optional("code"): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="one-time-code"
            )
        ),
        vol.Optional(CONF_PASSWORD): _PASSWORD,
        vol.Optional("resend", default=False): BooleanSelector(),
    }
)


class WaterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure all water accounts linked to one mobile number."""

    VERSION = 1
    _entry: ConfigEntry | None = None
    _phone: str
    _client: WaterClient

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which phone should receive a login code."""
        return await self._ask_phone("user", user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Opening a repair must never send a text message."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for explicit confirmation before sending an SMS."""
        self._entry = self._get_reauth_entry()
        return await self._ask_phone("reauth_confirm", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Refresh a session manually or upgrade a legacy entry."""
        self._entry = self._get_reconfigure_entry()
        return await self._ask_phone("reconfigure", user_input)

    async def _ask_phone(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Validate the phone and check for duplicates before requesting a code."""
        error = None
        if user_input is not None:
            phone = user_input["phone"].strip()
            stored_phone = self._entry.data.get("phone") if self._entry else None
            if not valid_phone(phone):
                error = "invalid_phone"
            elif valid_phone(stored_phone) and stored_phone != phone:
                error = "wrong_account"
            else:
                existing = await self.async_set_unique_id(
                    sha256(phone.encode()).hexdigest()
                )
                if existing is not None and existing is not self._entry:
                    return self.async_abort(reason="already_configured")
                self._phone = phone
                self._client = WaterClient(async_get_clientsession(self.hass), phone)
                error = await self._request_sms()
                if not error:
                    return await self.async_step_verify()

        return self.async_show_form(
            step_id=step_id,
            data_schema=_PHONE_SCHEMA,
            description_placeholders={"name": self._entry.title}
            if self._entry
            else None,
            errors={"base": error} if error else {},
        )

    async def _request_sms(self) -> str | None:
        """Limit attempts per phone across concurrent and restarted flows."""
        cooldowns = self.hass.data.setdefault(_COOLDOWNS, {})
        now = monotonic()
        for key, deadline in list(cooldowns.items()):
            if deadline <= now:
                del cooldowns[key]
        if self.unique_id in cooldowns:
            return "sms_cooldown"
        # Reserve before yielding to cover races and ambiguous network timeouts.
        cooldowns[self.unique_id] = now + _SMS_INTERVAL
        try:
            await self._client.async_send_sms()
        except RateLimited:
            return "rate_limited"
        except (SMSRejected, InvalidAuth):
            return "sms_rejected"
        except (WaterError, ClientError, TimeoutError):
            return "cannot_connect"
        return None

    async def async_step_verify(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Verify the submitted code or manually request a replacement."""
        error = None
        if user_input is not None:
            code = user_input.get("code", "").strip()
            if not code and user_input.get("resend"):
                error = await self._request_sms()
            elif not code.isascii() or not code.isdigit():
                error = "invalid_auth"
            else:
                try:
                    await self._client.async_login_sms(code)
                except InvalidAuth:
                    error = "invalid_auth"
                except NoHousehold:
                    error = "no_household"
                except RateLimited:
                    error = "rate_limited"
                except (WaterError, ClientError, TimeoutError):
                    error = "cannot_connect"
                else:
                    return await self.async_step_fallback(
                        {CONF_PASSWORD: user_input.get(CONF_PASSWORD)}
                    )

        return self.async_show_form(
            step_id="verify",
            data_schema=_VERIFY_SCHEMA,
            description_placeholders={"suffix": self._phone[-4:]},
            errors={"base": error} if error else {},
        )

    async def async_step_fallback(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow a password retry without requesting or replaying the SMS code."""
        errors = {}
        if user_input is not None:
            password = user_input.get(CONF_PASSWORD)
            if not password:
                return self._finish_login()
            try:
                await self._client.async_enable_fallback(password)
            except NoUsername:
                errors["base"] = "no_username"
            except InvalidAuth:
                errors["base"] = "invalid_password"
            except RateLimited:
                errors["base"] = "rate_limited"
            except (WaterError, ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                return self._finish_login()

        return self.async_show_form(
            step_id="fallback", data_schema=_FALLBACK_SCHEMA, errors=errors
        )

    def _finish_login(self) -> ConfigFlowResult:
        """Recheck collisions and replace legacy credentials, never store the code."""
        existing = self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, self.unique_id
        )
        if existing is not None and existing is not self._entry:
            return self.async_abort(reason="already_configured")
        data = {"phone": self._phone, **self._client.session_data}
        title = f"苏州高新区水费 ••••{self._phone[-4:]}"
        remember_client(self.hass, self._phone, self._client)
        if self._entry:
            return self.async_update_reload_and_abort(
                self._entry,
                unique_id=self.unique_id,
                title=self._entry.title if "phone" in self._entry.data else title,
                data=data,
            )
        return self.async_create_entry(title=title, data=data)
