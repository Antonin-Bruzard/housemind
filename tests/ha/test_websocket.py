"""WebSocket configuration, authorization and schema tests (S2, S3, S5, S9)."""

from __future__ import annotations

import re
from typing import Any

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.housemind as housemind
from custom_components.housemind.const import DOMAIN
from custom_components.housemind.ha.websocket import _bounded_number


async def _call(ws: Any, payload: dict[str, Any]) -> dict[str, Any]:
    await ws.send_json_auto_id(payload)
    response: dict[str, Any] = await ws.receive_json()
    return response


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    hass.states.async_set("sensor.example_solar", "3000")
    hass.states.async_set("sensor.example_load", "500")
    hass.states.async_set("sensor.example_grid", "100")
    hass.states.async_set("sensor.example_battery", "-200")
    hass.states.async_set("sensor.example_soc", "70")
    hass.states.async_set("binary_sensor.example_offpeak", "off")
    hass.states.async_set("switch.device_1", "off")
    hass.states.async_set("switch.device_2", "off")
    hass.states.async_set("input_boolean.device_3", "off")
    hass.states.async_set("sensor.device_1_power", "450")
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_admin_flow_configuration_and_plan(
    hass: HomeAssistant, hass_ws_client: Any, hass_access_token: str
) -> None:
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        response = await _call(ws, {"type": "housemind/config/get"})
        assert response["success"] is True
        assert response["result"]["devices"] == []
        assert response["result"]["energy"]["mode"] == "estimated"
        assert response["result"]["energy"]["margin_w"] == 100.0

        response = await _call(ws, {"type": "housemind/devices/list"})
        assert response["success"] is True
        assert response["result"] == {"devices": []}

        response = await _call(
            ws,
            {
                "type": "housemind/energy/set",
                "solar_power": "sensor.example_solar",
                "load_power": "sensor.example_load",
                "grid_power": "sensor.example_grid",
                "battery_power": "sensor.example_battery",
                "battery_soc": "sensor.example_soc",
                "offpeak_entity": "binary_sensor.example_offpeak",
                "mode": "grid",
                "margin_w": 50,
                "soc_min": 10,
                "allow_discharge": True,
                "battery_use_cap": False,
                "discharge_cap_w": 3000,
                "charge_deadband_w": 25,
                "grid_max_w": 9000,
                "fail_safe": True,
                "max_age_s": 30,
            },
        )
        assert response["success"] is True
        energy = response["result"]["energy"]
        assert energy["solar_power"] == "sensor.example_solar"
        assert energy["offpeak_entity"] == "binary_sensor.example_offpeak"
        assert energy["mode"] == "grid"
        assert energy["margin_w"] == 50.0
        assert energy["grid_max_w"] == 9000.0

        response = await _call(ws, {"type": "housemind/plan/get"})
        assert response["success"] is True
        plan = response["result"]
        assert plan["budget_valid"] is True
        assert plan["sources"]["solar_w"] == 3000.0
        assert plan["granted_consumers"] == 0
        assert plan["consumers"] == []

        response = await _call(
            ws,
            {
                "type": "housemind/devices/add",
                "name": "Device 1",
                "entity_id": "switch.device_1",
                "power_w": 1000,
                "priority": 10,
                "measured_power_entity": "sensor.device_1_power",
                "base_flexibility": "preemptible",
                "hc_fallback": True,
            },
        )
        assert response["success"] is True
        device = response["result"]["device"]
        key = device["key"]
        assert re.fullmatch(r"[0-9a-f]{16}", key)
        assert key not in device["name"].lower()
        assert device["name"] == "Device 1"
        assert device["entity_id"] == "switch.device_1"
        assert device["power_w"] == 1000.0
        assert device["measured_power_entity"] == "sensor.device_1_power"

        await hass.async_block_till_done()
        response = await _call(ws, {"type": "housemind/devices/list"})
        assert response["result"]["devices"][0]["key"] == key

        response = await _call(ws, {"type": "housemind/config/get"})
        assert response["result"]["devices"][0]["key"] == key
        assert response["result"]["energy"]["solar_power"] == "sensor.example_solar"

        response = await _call(
            ws,
            {
                "type": "housemind/devices/update",
                "key": key,
                "name": "Device Renamed",
                "priority": 5,
                "manual_grace_s": 60,
            },
        )
        assert response["success"] is True
        updated = response["result"]["device"]
        assert updated["name"] == "Device Renamed"
        assert updated["priority"] == 5
        assert updated["manual_grace_s"] == 60
        assert updated["entity_id"] == "switch.device_1"
        device_entry = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, key)})
        assert device_entry is not None
        assert device_entry.name == "Device Renamed"

        await hass.async_block_till_done()
        response = await _call(ws, {"type": "housemind/plan/get"})
        assert response["result"]["consumers"][0]["name"] == "Device Renamed"
        assert response["result"]["consumers"][0]["priority"] == 5
        assert response["result"]["consumers"][0]["flexibility"] == "preemptible"
        assert response["result"]["consumers"][0]["power_w"] == 1000.0

        response = await _call(ws, {"type": "housemind/devices/remove", "key": key})
        assert response["success"] is True
        assert response["result"] == {"removed": key}
        await hass.async_block_till_done()
        response = await _call(ws, {"type": "housemind/devices/list"})
        assert response["result"]["devices"] == []
    finally:
        await ws.close()


async def test_energy_set_partial_merge_and_null_values(
    hass: HomeAssistant, hass_ws_client: Any, hass_access_token: str
) -> None:
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        assert (
            await _call(
                ws,
                {
                    "type": "housemind/energy/set",
                    "solar_power": "sensor.example_solar",
                    "load_power": "sensor.example_load",
                    "margin_w": 20,
                },
            )
        )["success"]
        response = await _call(
            ws,
            {"type": "housemind/energy/set", "solar_power": None, "mode": "estimated"},
        )
        assert response["success"] is True
        energy = response["result"]["energy"]
        assert energy["solar_power"] is None
        assert energy["load_power"] == "sensor.example_load"
        assert energy["margin_w"] == 20.0
        assert energy["mode"] == "estimated"
    finally:
        await ws.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"sensor": {"bad": 1}},
        {"type": "housemind/energy/set", "unknown_field": 1},
        {"type": "housemind/energy/set", "solar_power": "switch.device_1"},
        {"type": "housemind/energy/set", "solar_power": "sensor.does_not_exist"},
        {"type": "housemind/energy/set", "solar_power": 123},
        {"type": "housemind/energy/set", "offpeak_entity": "sensor.example_solar"},
        {"type": "housemind/energy/set", "mode": "bogus"},
        {"type": "housemind/energy/set", "margin_w": -1},
        {"type": "housemind/energy/set", "margin_w": 100_001},
        {"type": "housemind/energy/set", "margin_w": True},
        {"type": "housemind/energy/set", "soc_min": 101},
        {"type": "housemind/energy/set", "allow_discharge": "yes"},
        {"type": "housemind/energy/set", "grid_max_w": -5},
        {"type": "housemind/energy/set", "max_age_s": -1},
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "sensor.example_solar",
            "power_w": 100,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.does_not_exist",
            "power_w": 100,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": -1,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "priority": 0,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "priority": 101,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "min_on_s": -1,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "manual_grace_s": 604_801,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "base_flexibility": "bogus",
        },
        {
            "type": "housemind/devices/add",
            "name": "",
            "entity_id": "switch.device_2",
            "power_w": 100,
        },
        {
            "type": "housemind/devices/add",
            "name": 123,
            "entity_id": "switch.device_2",
            "power_w": 100,
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "priority": "high",
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "measured_power_entity": "switch.device_1",
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "measured_power_entity": "sensor.does_not_exist",
        },
        {
            "type": "housemind/devices/add",
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 100,
            "extra": 1,
        },
        {"type": "housemind/devices/update", "key": "abc", "priority": 0},
        {"type": "housemind/devices/update", "key": "BAD", "priority": 1},
        {"type": "housemind/devices/update", "key": "abc", "entity_id": "sensor.example_solar"},
        {"type": "housemind/devices/remove", "key": "BAD"},
        {"type": "housemind/config/get", "extra": 1},
        {"type": "housemind/plan/get", "extra": 1},
    ],
)
async def test_strict_schemas_and_bounds(
    hass: HomeAssistant,
    hass_ws_client: Any,
    hass_access_token: str,
    payload: dict[str, Any],
) -> None:
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        if "type" not in payload:
            payload = {"type": "housemind/energy/set", **payload}
        response = await _call(ws, payload)
        assert response["success"] is False
        assert response["error"]["code"] in {"invalid_format", "not_found"}
    finally:
        await ws.close()


async def test_unknown_device_errors(
    hass: HomeAssistant, hass_ws_client: Any, hass_access_token: str
) -> None:
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        response = await _call(
            ws, {"type": "housemind/devices/update", "key": "unknown_key", "priority": 5}
        )
        assert response["error"]["code"] == "not_found"
        response = await _call(ws, {"type": "housemind/devices/remove", "key": "unknown_key"})
        assert response["error"]["code"] == "not_found"
    finally:
        await ws.close()


async def test_non_admin_is_denied_write_and_config_commands(
    hass: HomeAssistant,
    hass_ws_client: Any,
    hass_read_only_access_token: str,
) -> None:
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    try:
        denied = [
            {"type": "housemind/config/get"},
            {"type": "housemind/energy/set", "margin_w": 50},
            {"type": "housemind/devices/list"},
            {
                "type": "housemind/devices/add",
                "name": "Device 2",
                "entity_id": "switch.device_2",
                "power_w": 100,
            },
            {"type": "housemind/devices/update", "key": "abc", "priority": 5},
            {"type": "housemind/devices/remove", "key": "abc"},
            {"type": "housemind/plan/get"},
        ]
        for payload in denied:
            response = await _call(ws, payload)
            assert response["success"] is False, payload
            assert response["error"]["code"] == "unauthorized", payload
    finally:
        await ws.close()


async def test_websocket_commands_when_not_loaded(
    hass: HomeAssistant, hass_ws_client: Any, hass_access_token: str
) -> None:
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        response = await _call(ws, {"type": "housemind/plan/get"})
        assert response["success"] is False
        assert response["error"]["code"] == "unknown_command"
    finally:
        await ws.close()
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        payloads = [
            {"type": "housemind/config/get"},
            {"type": "housemind/energy/set", "margin_w": 50},
            {"type": "housemind/devices/list"},
            {
                "type": "housemind/devices/add",
                "name": "Device 2",
                "entity_id": "switch.device_1",
                "power_w": 100,
            },
            {"type": "housemind/devices/update", "key": "abc", "priority": 5},
            {"type": "housemind/devices/remove", "key": "abc"},
            {"type": "housemind/plan/get"},
        ]
        for payload in payloads:
            response = await _call(ws, payload)
            assert response["success"] is False, payload
            assert response["error"]["code"] == "not_found", payload
    finally:
        await ws.close()


async def test_non_admin_plan_get_before_configuration(
    hass: HomeAssistant,
    hass_ws_client: Any,
    hass_read_only_access_token: str,
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    try:
        response = await _call(ws, {"type": "housemind/plan/get"})
        assert response["success"] is False
        assert response["error"]["code"] == "unauthorized"
    finally:
        await ws.close()


def test_bounded_number_rejects_non_finite() -> None:
    with pytest.raises(vol.Invalid):
        _bounded_number(0, 1000)(float("nan"))
    with pytest.raises(vol.Invalid):
        _bounded_number(0, 1000)(float("inf"))
    assert _bounded_number(0, 1000)(5) == 5.0


async def test_commands_without_devices_module(
    hass: HomeAssistant,
    hass_ws_client: Any,
    hass_access_token: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(housemind, "MODULES", [])
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        response = await _call(ws, {"type": "housemind/config/get"})
        assert response["success"] is True
        assert response["result"]["devices"] == []
        response = await _call(ws, {"type": "housemind/devices/list"})
        assert response["result"] == {"devices": []}
        for payload in (
            {
                "type": "housemind/devices/add",
                "name": "Device 2",
                "entity_id": "switch.device_2",
                "power_w": 100,
            },
            {"type": "housemind/devices/update", "key": "abc", "priority": 5},
            {"type": "housemind/devices/remove", "key": "abc"},
        ):
            response = await _call(ws, payload)
            assert response["success"] is False
            assert response["error"]["code"] == "not_found"
    finally:
        await ws.close()


async def test_add_key_retry_and_validation_errors(
    hass: HomeAssistant,
    hass_ws_client: Any,
    hass_access_token: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_access_token)
    try:
        response = await _call(
            ws,
            {
                "type": "housemind/devices/add",
                "name": "Device 1",
                "entity_id": "switch.device_1",
                "power_w": 100,
            },
        )
        assert response["success"] is True
        first_key = response["result"]["device"]["key"]

        keys = iter([first_key, "freshkey123", "freshkey456"])
        monkeypatch.setattr(
            "custom_components.housemind.ha.websocket.ids.generate_key",
            lambda: next(keys),
        )
        response = await _call(
            ws,
            {
                "type": "housemind/devices/add",
                "name": "Device 2",
                "entity_id": "switch.device_2",
                "power_w": 100,
            },
        )
        assert response["success"] is True
        second_key = response["result"]["device"]["key"]
        assert second_key == "freshkey123"

        response = await _call(
            ws,
            {
                "type": "housemind/devices/add",
                "name": "Device 3",
                "entity_id": "switch.device_1",
                "power_w": 100,
            },
        )
        assert response["success"] is False
        assert response["error"]["code"] == "invalid_format"

        response = await _call(
            ws,
            {
                "type": "housemind/devices/update",
                "key": second_key,
                "entity_id": "switch.device_1",
            },
        )
        assert response["success"] is False
        assert response["error"]["code"] == "invalid_format"

        response = await _call(
            ws,
            {
                "type": "housemind/devices/update",
                "key": second_key,
                "measured_power_entity": "sensor.missing_measured",
            },
        )
        assert response["success"] is False
        assert response["error"]["code"] == "invalid_format"

        response = await _call(
            ws,
            {
                "type": "housemind/devices/update",
                "key": second_key,
                "priority": 7,
            },
        )
        assert response["success"] is True
        assert response["result"]["device"]["priority"] == 7
    finally:
        await ws.close()
