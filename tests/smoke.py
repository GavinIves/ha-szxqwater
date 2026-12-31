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
USER = "synthetic1234"
PASS = "offline-password"


class OfflineResolver(ThreadedResolver):
    """Avoid starting HA multicast DNS for this isolated test."""

    async def resolve(self, *args, **kwargs):
        raise AssertionError("Unexpected network request")

    async def real_close(self):
        await super().close()


def household(suffix: str) -> dict:
    """Exercise the real parsers, including removal of identifying attributes."""
    from custom_components.szxqwater.parse import bills, readings, tiers

    now = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
    private_field = "synthetic-customer-secret"
    data, _ = bills(
        {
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
                    "N_JE": 2.7,
                    "I_SL": 1,
                    "I_XiaoZhang": 1,
                },
            ],
        },
        now.date(),
    )
    data.update(
        readings(
            {
                "S_ZhangDanXX": [
                    {
                        "S_BSH": private_field,
                        "S_CollectDate": "2026-12-16 15:00:00",
                        "S_CollectNum": "11.00",
                    },
                    {
                        "S_BSH": private_field,
                        "S_CollectDate": "2026-12-15 15:00:00",
                        "S_CollectNum": "10.55",
                    },
                ]
            }
        )
    )
    data.update(
        tiers([{"S_JieTiMC": "第一阶梯", "N_DJ": 2.7, "I_SL": 2, "N_JieTiJE": 5.4}])
    )
    data.update(
        label=f"户号 ••••{suffix}",
        last_update=now,
        session_started=now,
        session_expires=None,
    )
    assert private_field not in str(data)
    return data


def prepare(directory: str) -> None:
    """Copy the component into a fresh configuration directory."""
    src = ROOT / COMP
    dst = Path(directory) / COMP
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    assert all((dst / n).is_file() for n in ["manifest.json", "api.py", "sensor.py"])


async def run(hass: HomeAssistant) -> None:
    """Load the actual integration, registries, forms and sensor platform."""
    loader.async_setup(hass)
    hass.config.skip_pip = True
    hass.config.language = "zh-Hans"
    hass.config_entries = ce = config_entries.ConfigEntries(hass, {})
    assert DOMAIN in await loader.async_get_custom_components(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    from custom_components.szxqwater.api import (
        InvalidAuth,
        NoHousehold,
        RateLimited,
        WaterClient,
        WaterError,
    )

    print("Core", __version__, "ready", flush=True)
    with (
        patch(
            "homeassistant.helpers.aiohttp_client._async_make_resolver",
            new=lambda hass: OfflineResolver(),
        ),
        patch.object(WaterClient, "async_validate", new_callable=AsyncMock) as validate,
        patch.object(WaterClient, "async_fetch", new_callable=AsyncMock) as fetch,
    ):
        fetch.return_value = {
            "house_1": household("0001"),
            "house_2": household("0002"),
        }
        form = await ce.flow.async_init(DOMAIN, context={"source": "user"})
        assert form["type"] == "form" and form["step_id"] == "user", form
        view = _BaseFlowManagerView(ce.flow)
        fields = view._prepare_result_json(form)["data_schema"]
        assert [f["name"] for f in fields] == ["username", "password"]
        assert fields[-1]["selector"]["text"]["type"] == "password"
        translated = await async_get_translations(hass, "zh-Hans", "config", [DOMAIN])
        assert any("密码" in value for value in translated.values()), translated
        print("Chinese UI and masked password selector passed")
        creds = {"username": " " + USER + " ", "password": PASS}
        for ex, key in [
            (InvalidAuth, "invalid_auth"),
            (NoHousehold, "no_household"),
            (WaterError, "cannot_connect"),
            (TimeoutError, "cannot_connect"),
        ]:
            validate.side_effect = ex()
            form = await ce.flow.async_configure(form["flow_id"], creds)
            assert form["type"] == "form" and form["errors"] == {"base": key}, form
        validate.side_effect = None
        done = await ce.flow.async_configure(form["flow_id"], creds)
        assert done["type"] == "create_entry", done
        entry = done["result"]
        await hass.async_block_till_done()
        assert entry.state == config_entries.ConfigEntryState.LOADED, entry.state
        assert entry.data["username"] == USER and USER not in entry.title
        assert entry.runtime_data.update_interval == timedelta(days=1)
        assert fetch.await_count == 1, fetch.await_count
        dupe = await ce.flow.async_init(DOMAIN, context={"source": "user"}, data=creds)
        assert dupe["type"] == "abort" and dupe["reason"] == "already_configured", dupe
        print(
            "Entry setup, errors, duplicate guard and daily interval passed", flush=True
        )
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

        assert float(get_state("house_1_bill_amount").state) == 5.4
        assert (
            get_state("house_1_bill_amount").attributes["unit_of_measurement"] == "CNY"
        )
        assert get_state("house_1_bill_usage").attributes["unit_of_measurement"] == "m³"
        assert get_state("house_1_bill_date").state == "2026-12-15"
        assert get_state("house_1_reading_time").state.startswith("2026-12-16T")
        assert len(states) == 46 and len(ents) == 66
        assert (
            get_state("house_1_latest_reading").attributes["state_class"]
            == "total_increasing"
        )
        assert get_state("house_1_latest_reading").attributes["device_class"] == "water"
        assert len(get_state("house_1_bill_period").attributes["bills"]) == 2
        assert len(get_state("house_1_bill_period").attributes["tiers"]) == 1
        assert len(get_state("house_1_latest_reading").attributes["readings"]) == 2
        assert get_state("house_1_payment_status").state == "unpaid"
        assert float(get_state("house_1_daily_usage").state) == 0.45
        assert float(get_state("house_1_year_amount").state) == 8.1
        assert float(get_state("house_1_net_due").state) == 1.3
        assert "synthetic-customer-secret" not in str(states)
        assert "金额" in get_state("house_1_bill_amount").name, get_state(
            "house_1_bill_amount"
        ).name
        assert all(USER not in str(v) and PASS not in str(v) for v in states)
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
            done = await ce.flow.async_configure(
                form["flow_id"], {"password": PASS + step}
            )
            assert done["type"] == "abort", done
            await hass.async_block_till_done()
            assert entry.data["password"] == PASS + step
            assert entry.state == config_entries.ConfigEntryState.LOADED, entry.state
            print(source, done["reason"], "passed", flush=True)
        assert await ce.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state == config_entries.ConfigEntryState.NOT_LOADED
        assert all(v.state == "unavailable" for v in hass.states.async_all("sensor"))
        print("Unload passed", flush=True)


async def main(directory: str) -> None:
    """Always release HA resources, including on an assertion failure."""
    hass = HomeAssistant(directory)
    try:
        await run(hass)
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT / "tests", prefix="ha-check-") as d:
        prepare(d)
        asyncio.run(main(d))
