"""Offline smoke test with Home Assistant Core 2026.12.2.

Run python tests/smoke.py with Core installed. The temporary HA instance
uses synthetic households and denies network lookups.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import ThreadedResolver
from homeassistant import bootstrap, config_entries, loader
from homeassistant.const import __version__
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.data_entry_flow import _BaseFlowManagerView
from homeassistant.helpers.translation import async_get_translations
from homeassistant.helpers.update_coordinator import UpdateFailed

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "szxqwater"
COMP = Path("custom_components") / DOMAIN
PHONE = "13" + "0" * 9
CODE = "012345"
PASSWORD = "offline-example"
PORTAL_USER = "mock-user"
SESSION = {"token": "mock-session", "session_started": "2026-12-16T08:00:00+00:00"}
COOLDOWNS = "szxqwater_sms_cooldowns"


class OfflineResolver(ThreadedResolver):
    """Avoid starting HA multicast DNS for this isolated test."""

    async def resolve(self, *args, **kwargs):
        raise AssertionError("Unexpected network request")

    async def real_close(self):
        await super().close()


def household(suffix: str) -> dict:
    """Exercise the real parsers, including removal of identifying attributes."""
    from custom_components.szxqwater.parse import bills

    now = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
    private_field = "synthetic-customer-secret"
    data = bills(
        {
            "wT1UL": "216",
            "wT2UL": "300",
            "N_YuCunKJE": 1.4,
            "N_QianFeiJE": 2.7,
            "S_HM": private_field,
            "S_ZhangDanXX": [
                {
                    "I_ZhangWuNY": "202612",
                    "DL_KaiZhang": "2026-12-15",
                    "I_ShangCiCM": 7,
                    "I_BenCiCM": 9,
                    "N_JieYu_ShangQi": 0,
                    "N_JieYu_BenQi": "0",
                    "N_JE": "5.4",
                    "I_SL": "2",
                    "I_XiaoZhang": 0,
                    "I_FeeID": private_field,
                },
                {
                    "I_ZhangWuNY": "202611",
                    "DL_KaiZhang": "2026-11-15",
                    "I_ShangCiCM": 6,
                    "I_BenCiCM": 7,
                    "N_JieYu_ShangQi": 0,
                    "N_JieYu_BenQi": "0",
                    "N_JE": 2.7,
                    "I_SL": 1,
                    "I_XiaoZhang": 1,
                },
            ],
        },
        now.date(),
    )
    data.update(
        label=f"户号 ••••{suffix}",
        last_update=now,
        session_started=now - timedelta(hours=24),
        session_age_hours=24.0,
    )
    assert private_field not in str(data)
    return data


def prepare(directory: str) -> None:
    """Copy the component into a fresh configuration directory."""
    src = ROOT / COMP
    dst = Path(directory) / COMP
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    assert all((dst / n).is_file() for n in ["manifest.json", "api.py", "sensor.py"])


async def run(hass: HomeAssistant, restart: int) -> None:
    """Load the actual integration, registries, forms and sensor platform."""
    loader.async_setup(hass)
    hass.config.skip_pip = True
    hass.config.language = "zh-Hans"
    hass.config_entries = ce = config_entries.ConfigEntries(hass, {})
    assert DOMAIN in await loader.async_get_custom_components(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    from custom_components.szxqwater.api import (
        _HOUSEHOLDS,
        _LOGIN,
        InvalidAuth,
        NoHousehold,
        RateLimited,
        WaterClient,
        WaterError,
        _Expired,
    )

    print("Core", __version__, "ready", flush=True)
    real_login = WaterClient.async_login_sms
    real_fallback = WaterClient.async_enable_fallback
    next_token = SESSION["token"]

    def portal(path, params=None, body=None):
        if path == _HOUSEHOLDS:
            return [{"CustomerNO": "synthetic-household"}]
        assert path == _LOGIN
        if body["DengLuFangShi"] == 1:
            assert body["S_YZM"] == CODE
        else:
            assert body["DengLuFangShi"] == 3
            assert body["S_UserFlag"] == PORTAL_USER
            assert PASSWORD not in str(body)
        return {
            "ReturnCode": 1,
            "Token": next_token,
            "ReturnData": [{"S_UserPhone": PHONE, "S_UserFlag": PORTAL_USER}],
        }

    with (
        patch(
            "homeassistant.helpers.aiohttp_client._async_make_resolver",
            new=lambda hass: OfflineResolver(),
        ),
        patch.object(WaterClient, "async_send_sms", new_callable=AsyncMock) as send,
        patch.object(
            WaterClient, "async_login_sms", autospec=True, side_effect=real_login
        ) as login,
        patch.object(
            WaterClient,
            "async_enable_fallback",
            autospec=True,
            side_effect=real_fallback,
        ) as fallback,
        patch.object(WaterClient, "_request", side_effect=portal) as request,
        patch("custom_components.szxqwater.api.datetime") as clock,
        patch.object(WaterClient, "async_fetch", new_callable=AsyncMock) as fetch,
    ):
        clock.now.return_value = datetime.fromisoformat(SESSION["session_started"])
        fetch.return_value = {
            "house_1": household("0001"),
            "house_2": household("0002"),
        }

        async def finish(form, token, password=None):
            """Drive the real sign-in methods against synthetic portal responses."""
            nonlocal next_token
            next_token = token
            data = {"code": CODE}
            if password:
                data["password"] = password
            return await ce.flow.async_configure(form["flow_id"], data)

        if restart:
            await check_restart(hass, send, login, fetch, finish, restart)
            return

        form = await ce.flow.async_init(DOMAIN, context={"source": "user"})
        assert form["type"] == "form" and form["step_id"] == "user", form
        view = _BaseFlowManagerView(ce.flow)
        fields = view._prepare_result_json(form)["data_schema"]
        assert [f["name"] for f in fields] == ["phone"]
        translated = await async_get_translations(hass, "zh-Hans", "config", [DOMAIN])
        assert any("验证码" in value for value in translated.values())
        form = await ce.flow.async_configure(form["flow_id"], {"phone": "123"})
        assert form["errors"] == {"base": "invalid_phone"}
        send.assert_not_called()
        form = await ce.flow.async_configure(form["flow_id"], {"phone": PHONE})
        assert form["step_id"] == "verify", form
        fields = view._prepare_result_json(form)["data_schema"]
        assert {f["name"] for f in fields} == {"code", "password", "resend"}
        password_field = next(f for f in fields if f["name"] == "password")
        assert not password_field["required"]
        assert password_field["selector"]["text"]["type"] == "password"
        selector = next(f for f in fields if f["name"] == "code")["selector"]["text"]
        assert (
            selector["type"] == "password"
            and selector["autocomplete"] == "one-time-code"
        )
        send.assert_awaited_once()
        form = await ce.flow.async_configure(form["flow_id"], {"resend": True})
        assert form["errors"] == {"base": "sms_cooldown"}
        send.assert_awaited_once()
        login.assert_not_called()
        # Simulate expiry of the portal's per-number resend cooldown.
        hass.data[COOLDOWNS].clear()
        form = await ce.flow.async_configure(form["flow_id"], {"resend": True})
        assert form["step_id"] == "verify" and not form.get("errors")
        assert send.await_count == 2
        print("Chinese SMS UI, explicit send, resend and cooldown passed")
        for ex, key in [
            (InvalidAuth, "invalid_auth"),
            (NoHousehold, "no_household"),
            (RateLimited, "rate_limited"),
            (WaterError, "cannot_connect"),
            (TimeoutError, "cannot_connect"),
        ]:
            login.side_effect = ex()
            form = await ce.flow.async_configure(form["flow_id"], {"code": CODE})
            assert form["type"] == "form" and form["errors"] == {"base": key}, form
        login.side_effect = real_login
        done = await finish(form, SESSION["token"])
        assert login.await_args.args[-1] == CODE
        fallback.assert_not_called()
        assert done["type"] == "create_entry", done
        entry = done["result"]
        await hass.async_block_till_done()
        assert entry.state == config_entries.ConfigEntryState.LOADED, entry.state
        assert dict(entry.data) == {"phone": PHONE, **SESSION}
        assert PHONE not in entry.title
        assert entry.runtime_data.update_interval == timedelta(days=1)
        assert "recorder" not in hass.config.components
        from custom_components.szxqwater import statistics

        with patch.object(statistics, "get_instance") as recorder:
            await statistics.async_import_bills(hass, entry.runtime_data.data)
            recorder.assert_not_called()
        print("External statistics skipped cleanly without Recorder")
        assert fetch.await_count == 1, fetch.await_count
        dupe = await ce.flow.async_init(
            DOMAIN, context={"source": "user"}, data={"phone": PHONE}
        )
        assert dupe["type"] == "abort" and dupe["reason"] == "already_configured", dupe
        assert send.await_count == 2
        print("Entry setup, errors, duplicate guard and daily interval passed")
        states = hass.states.async_all("sensor")
        ents = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        uid = {e.unique_id: e.entity_id for e in ents}
        print(
            "Enabled",
            len(states),
            "registered",
            len(ents),
            [(v.entity_id, v.state) for v in states][:4],
        )
        assert len(ents) == len(uid)
        assert len(ents) == 2 * len(
            [e for e in ents if e.unique_id.startswith("house_1_")]
        )
        assert len(states) == len([e for e in ents if not e.disabled])
        assert {v.state for v in states}.isdisjoint({"unknown", "unavailable"}), [
            (v.entity_id, v.state) for v in states
        ]

        def get_state(uid_key):
            return hass.states.get(uid[uid_key])

        expected_sensors = {
            "arrears": 2.7,
            "prepaid": 1.4,
            "net_due": 1.3,
            "bill_period": "2026-12",
            "bill_date": "2026-12-15",
            "payment_status": "unpaid",
            "bill_amount": 5.4,
            "bill_usage": 2,
            "bill_unit_price": 2.7,
            "reading_start": 7,
            "reading_end": 9,
            "current_balance": 0,
            "previous_balance": 0,
            "previous_amount": 2.7,
            "previous_usage": 1,
            "year_amount": 8.1,
            "year_usage": 3,
            "bill_count": 2,
            "tier_1_limit": 216,
            "tier_2_limit": 300,
            "tier_1_remaining": 213,
            "session_started": "2026-12-15T08:00:00+00:00",
            "last_update": "2026-12-16T08:00:00+00:00",
        }
        assert len(states) == len(ents) == 46
        assert set(uid) == {
            f"{household_id}_{key}"
            for household_id in ("house_1", "house_2")
            for key in expected_sensors
        }
        for number in (1, 2):
            for key, expected in expected_sensors.items():
                state = get_state(f"house_{number}_{key}")
                actual = (
                    state.state if isinstance(expected, str) else float(state.state)
                )
                assert actual == expected, (key, actual, expected)
        assert (
            get_state("house_1_session_started").attributes["session_age_hours"] == 24.0
        )
        for key in (
            "tier_1_limit",
            "tier_2_limit",
            "tier_1_remaining",
            "bill_usage",
            "reading_end",
        ):
            assert get_state(f"house_1_{key}").attributes["unit_of_measurement"] == "m³"
        for key in ("current_balance", "year_amount", "bill_amount"):
            assert (
                get_state(f"house_1_{key}").attributes["unit_of_measurement"] == "CNY"
            )
        meter = get_state("house_1_reading_end")
        assert meter.attributes["state_class"] == "total_increasing"
        assert meter.attributes["device_class"] == "water"
        history = get_state("house_1_bill_period").attributes
        assert len(history["bills"]) == 2 and "tiers" not in history
        print("All 23 sensors per household and cumulative water metadata passed")
        assert "synthetic-customer-secret" not in str(states)
        assert "金额" in get_state("house_1_bill_amount").name, get_state(
            "house_1_bill_amount"
        ).name
        assert all(
            value not in str(states) for value in (PHONE, CODE, SESSION["token"])
        )
        assert (
            len(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id))
            == 2
        )
        fetch.return_value = {
            "house_1": {**household("0001"), "bill_amount": 33.75},
            "house_2": household("0002"),
        }
        await entry.runtime_data.async_refresh()
        assert fetch.await_count == 2
        assert float(get_state("house_1_bill_amount").state) == 33.75
        assert float(get_state("house_2_bill_amount").state) == 5.4
        fetch.side_effect = RateLimited()
        with unittest.TestCase().assertLogs(level="ERROR"):
            await entry.runtime_data.async_refresh()
        failure = entry.runtime_data.last_exception
        assert isinstance(failure, UpdateFailed)
        assert failure.retry_after == 86400
        assert not entry.runtime_data.last_update_success
        assert not ce.flow.async_progress_by_handler(DOMAIN)
        fetch.side_effect = None
        await entry.runtime_data.async_refresh()
        assert entry.runtime_data.last_update_success
        print("Rate limit reported to Home Assistant with a 24-hour retry delay")

        fetch.side_effect = WaterError()
        with unittest.TestCase().assertLogs(level="ERROR"):
            await entry.runtime_data.async_refresh()
        assert not entry.runtime_data.last_update_success
        assert not ce.flow.async_progress_by_handler(DOMAIN)
        assert get_state("house_1_bill_amount").state == "unavailable"
        fetch.side_effect = None
        await entry.runtime_data.async_refresh()
        assert float(get_state("house_1_bill_amount").state) == 33.75
        print("Independent household updates, transient failure and recovery passed")
        original = fetch.return_value
        fetch.return_value = {
            "house_1": household("0001"),
            "house_3": household("0003"),
        }
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert get_state("house_2_bill_amount").state == "unavailable"
        assert (
            len(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id))
            == 3
        )
        fetch.return_value = original
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert float(get_state("house_2_bill_amount").state) == 5.4
        print("Household discovery, unbind and rebind passed")
        for source, step in [
            ("reconfigure", "reconfigure"),
            ("reauth", "reauth_confirm"),
        ]:
            if source == "reauth":
                fetch.side_effect = InvalidAuth()
                with unittest.TestCase().assertLogs(level="ERROR"):
                    await entry.runtime_data.async_refresh()
                await hass.async_block_till_done()
                fetch.side_effect = None
                assert not entry.runtime_data.last_update_success
                active = ce.flow.async_progress_by_handler(DOMAIN)
                assert (
                    len(active) == 1 and active[0]["context"]["source"] == "reauth"
                ), active
                form = await ce.flow.async_configure(active[0]["flow_id"])
            else:
                ctx = {"source": source, "entry_id": entry.entry_id}
                form = await ce.flow.async_init(DOMAIN, context=ctx)
            assert form["type"] == "form" and form["step_id"] == step, form
            assert send.await_count == (2 if source == "reconfigure" else 3)
            previous = send.await_count
            form = await ce.flow.async_configure(
                form["flow_id"], {"phone": "15" + "0" * 9}
            )
            assert form["errors"] == {"base": "wrong_account"}, form
            assert send.await_count == previous
            hass.data[COOLDOWNS].clear()
            form = await ce.flow.async_configure(form["flow_id"], {"phone": PHONE})
            assert form["step_id"] == "verify"
            assert send.await_count == previous + 1
            fallback.side_effect = InvalidAuth()
            form = await finish(form, "mock-" + source, PASSWORD)
            assert form["step_id"] == "fallback" and form["errors"] == {
                "base": "invalid_password"
            }
            login_count = login.await_count
            fallback.side_effect = real_fallback
            use_password = source == "reauth"
            done = await ce.flow.async_configure(
                form["flow_id"], {"password": PASSWORD} if use_password else {}
            )
            assert login.await_count == login_count
            assert send.await_count == previous + 1
            assert done["type"] == "abort", done
            await hass.async_block_till_done()
            expected = {"phone": PHONE, **SESSION, "token": "mock-" + source}
            if use_password:
                assert fallback.await_args.args[-1] == PASSWORD
                assert entry.data["login_digest"] and PASSWORD not in str(entry.data)
                expected.update(
                    username=PORTAL_USER, login_digest=entry.data["login_digest"]
                )
            assert dict(entry.data) == expected
            assert entry.state == config_entries.ConfigEntryState.LOADED, entry.state
            print(source, done["reason"], "passed", flush=True)
        # Force exactly one failed read. The client's real fallback must renew
        # its token, retry the read and let the coordinator persist the new token.
        next_token = "mock-first-renewal"
        client = entry.runtime_data.client
        request.side_effect = [
            _Expired(),
            portal(_LOGIN, body={"DengLuFangShi": 3, "S_UserFlag": PORTAL_USER}),
            portal(_HOUSEHOLDS),
        ]

        async def renewed_fetch():
            assert await client._households() == ["synthetic-household"]
            return original

        fetch.side_effect = renewed_fetch
        await entry.runtime_data.async_refresh()
        assert entry.runtime_data.last_update_success
        assert entry.data["token"] == next_token
        assert client.session_data["token"] == next_token
        assert send.await_count == 4
        assert not ce.flow.async_progress_by_handler(DOMAIN)
        assert all(
            value not in str(hass.states.async_all("sensor"))
            for value in (entry.data["login_digest"], next_token, PASSWORD)
        )
        # Simulate a later update where a new login succeeds but the bill
        # service is rate limited. Its new token must still survive restart.
        next_token = "mock-renewed"

        async def rate_limited_after_renewal():
            await client._password_login(entry.data["login_digest"])
            raise RateLimited

        request.side_effect = portal
        fetch.side_effect = rate_limited_after_renewal
        with unittest.TestCase().assertLogs(level="ERROR"):
            await entry.runtime_data.async_refresh()
        assert not entry.runtime_data.last_update_success
        assert entry.data["token"] == next_token
        assert send.await_count == 4
        fetch.side_effect = None
        request.side_effect = portal
        print("Password retry, optional fallback, token renewal and persistence passed")
        assert await ce.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert float(get_state("house_1_reading_end").state) == 9
        assert await ce.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state == config_entries.ConfigEntryState.NOT_LOADED
        assert all(v.state == "unavailable" for v in hass.states.async_all("sensor"))
        print("Unload passed", flush=True)


async def check_restart(hass, send, login, fetch, finish, restart):
    """Load the persisted entry in a new Core instance, without a fresh OTP."""
    ce = hass.config_entries
    (entry,) = ce.async_entries(DOMAIN)
    saved = {
        "phone": PHONE,
        **SESSION,
        "token": "mock-renewed",
        "username": PORTAL_USER,
        "login_digest": entry.data["login_digest"],
    }
    assert dict(entry.data) == saved
    if restart == 2:
        # A stale hand-off from a parallel flow cannot override the saved session.
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        from custom_components.szxqwater import remember_client
        from custom_components.szxqwater.api import WaterClient

        stale = WaterClient(async_get_clientsession(hass), PHONE, token="stale")
        remember_client(hass, PHONE, stale)
    assert await ce.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state == config_entries.ConfigEntryState.LOADED
    assert entry.runtime_data.client.session_data["token"] == saved["token"]
    assert (
        entry.runtime_data.client.session_data["login_digest"] == saved["login_digest"]
    )
    fetch.assert_awaited_once()
    login.assert_not_called()
    send.assert_not_called()
    print(f"Core restart {restart} restored the previous session with no SMS")
    if restart == 1:
        assert await ce.async_unload(entry.entry_id)
        return
    for incomplete in ({"phone": PHONE}, {"token": "missing-phone"}):
        await ce.async_unload(entry.entry_id)
        ce.async_update_entry(entry, data=incomplete)
        with unittest.TestCase().assertLogs(level="WARNING"):
            assert not await ce.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        (flow,) = ce.flow.async_progress_by_handler(DOMAIN)
        assert flow["context"]["source"] == "reauth"
        ce.flow.async_abort(flow["flow_id"])
        login.assert_not_called()
        send.assert_not_called()
        fetch.assert_awaited_once()
    print("Missing phone or token requested manual reauthentication without SMS")

    # A pre-SMS entry must be repaired explicitly and discard its stale fields.
    entry_id = entry.entry_id
    await ce.async_unload(entry_id)
    ce.async_update_entry(
        entry,
        data={"username": "legacy", "password": "obsolete"},
        unique_id="legacy-example",
    )
    with unittest.TestCase().assertLogs(level="WARNING"):
        assert not await ce.async_setup(entry_id)
    await hass.async_block_till_done()
    (flow,) = ce.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["source"] == "reauth"
    send.assert_not_called()
    form = await ce.flow.async_configure(flow["flow_id"], {"phone": PHONE})
    assert form["step_id"] == "verify", form
    send.assert_awaited_once()
    done = await finish(form, "mock-repaired")
    assert done["reason"] == "reauth_successful", done
    await hass.async_block_till_done()
    assert ce.async_get_entry(entry_id) is entry
    assert dict(entry.data) == {"phone": PHONE, **SESSION, "token": "mock-repaired"}
    assert entry.state == config_entries.ConfigEntryState.LOADED
    assert await ce.async_unload(entry_id)
    print("Legacy entry repaired in place, obsolete credentials removed")


async def main(directory: str, restart: int) -> None:
    """Always release HA resources, including on an assertion failure."""
    hass = HomeAssistant(directory)
    try:
        await run(hass, restart)
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT / "tests", prefix="ha-check-") as d:
        prepare(d)
        for restart in range(3):
            asyncio.run(main(d, restart=restart))
