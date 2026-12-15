"""Integration tests for entities, hot devices, storage loading and card (A31, A33, A35, A40, S4)."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.housemind.const import DOMAIN
from custom_components.housemind.core.contract import Reason
from custom_components.housemind.ha import ids
from custom_components.housemind.ha.card import (
    CARD_URL_PATH,
    async_register_card,
    card_path,
)
from custom_components.housemind.ha.entity import CORE_DEVICE_IDENTIFIER
from custom_components.housemind.sensor import EnergyPlanSensor

GOOD_DEVICE: dict[str, Any] = {
    "name": "Device 1",
    "entity_id": "switch.device_1",
    "power_w": 1000,
    "priority": 10,
    "min_on_s": 0,
    "min_off_s": 0,
    "manual_grace_s": 300,
}

SECOND_DEVICE: dict[str, Any] = {
    "name": "Device 2",
    "entity_id": "switch.device_2",
    "power_w": 500,
    "priority": 20,
    "min_on_s": 0,
    "min_off_s": 0,
}

ENERGY: dict[str, Any] = {
    "solar_power": "sensor.example_solar",
    "load_power": "sensor.example_load",
    "grid_power": "sensor.example_grid",
    "battery_power": "sensor.example_battery",
    "battery_soc": "sensor.example_soc",
    "offpeak_entity": "binary_sensor.example_offpeak",
    "margin_w": 100,
    "max_age_s": 30,
}


def _put_config(hass_storage: dict[str, Any], data: dict[str, Any], version: int = 2) -> None:
    hass_storage["housemind"] = {
        "version": version,
        "minor_version": 1,
        "key": "housemind",
        "data": data,
    }


def _put_state(hass_storage: dict[str, Any], data: dict[str, Any]) -> None:
    hass_storage["housemind_state"] = {
        "version": 2,
        "minor_version": 1,
        "key": "housemind_state",
        "data": data,
    }


def _set_energy_states(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.example_solar", "3000")
    hass.states.async_set("sensor.example_load", "500")
    hass.states.async_set("sensor.example_grid", "100")
    hass.states.async_set("sensor.example_battery", "-200")
    hass.states.async_set("sensor.example_soc", "70")
    hass.states.async_set("binary_sensor.example_offpeak", "off")


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_core_entities_without_configuration(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    coordinator = entry.runtime_data.coordinator
    for suffix in ("available_power", "base_load", "grid_import", "plan"):
        entity_id = f"sensor.{ids.energy_unique_id(suffix)}"
        state = hass.states.get(entity_id)
        assert state is not None
        registry = er.async_get(hass)
        assert (
            registry.async_get_entity_id("sensor", DOMAIN, ids.energy_unique_id(suffix))
            == entity_id
        )
    plan_state = hass.states.get("sensor.housemind_energy_plan")
    assert plan_state is not None
    assert plan_state.state == "0"
    attributes = plan_state.attributes
    assert attributes["consumers"] == []
    assert attributes["available_w"] == 0.0
    assert attributes["granted_w"] == 0.0
    assert attributes["budget_valid"] is False
    assert attributes["budget_reason"] == "sensors_unavailable"
    assert attributes["sources"] == {
        "solar_w": None,
        "load_w": None,
        "grid_w": None,
        "battery_w": None,
        "battery_soc": None,
    }
    assert attributes["unavailable_sources"] == ["solar", "load", "grid", "battery"]
    assert attributes["safety_stop_after_s"] == 30.0
    assert hass.states.get("sensor.housemind_energy_available_power").state == "unknown"
    assert hass.states.get("sensor.housemind_energy_base_load").state == "unknown"
    assert hass.states.get("sensor.housemind_energy_grid_import").state == "unknown"
    assert coordinator.granted_count == 0


async def test_device_entities_and_select_force(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    _set_energy_states(hass)
    hass.states.async_set("switch.device_1", "off")
    calls: list[tuple[str, str, str]] = []

    def record(call: Any) -> None:
        calls.append((call.domain, call.service, call.data["entity_id"]))

    hass.services.async_register("homeassistant", "turn_on", record)
    hass.services.async_register("homeassistant", "turn_off", record)

    _put_config(
        hass_storage,
        {
            "energy": ENERGY,
            "modules": {"devices": {"devices": {"device_1": GOOD_DEVICE}}},
        },
    )
    await _setup(hass)

    key = "device_1"
    plan_state = hass.states.get("sensor.housemind_energy_plan")
    assert plan_state is not None
    assert plan_state.state == "1"
    assert plan_state.attributes["consumers"] == [
        {
            "module": "devices",
            "key": key,
            "name": "Device 1",
            "priority": 10,
            "flexibility": "preemptible",
            "power_w": 1000.0,
            "granted": True,
            "reason": "ok",
            "reserved_w": 1000.0,
            "preempted_by": None,
        }
    ]
    assert plan_state.attributes["available_w"] == 2600.0
    assert plan_state.attributes["granted_w"] == 1000.0
    assert plan_state.attributes["budget_valid"] is True
    assert plan_state.attributes["budget_reason"] is None
    assert plan_state.attributes["sources"]["solar_w"] == 3000.0
    assert plan_state.attributes["unavailable_sources"] == []
    assert "presence" not in plan_state.attributes

    for entity_suffix, domain in (
        ("granted_power", "sensor"),
        ("runtime_today", "sensor"),
        ("decision", "sensor"),
        ("force", "select"),
    ):
        unique_id = ids.device_unique_id(key, entity_suffix)
        entity_id = f"{domain}.{unique_id}"
        assert entity_id.startswith(f"{domain}.housemind_devices_")
        assert hass.states.get(entity_id) is not None
        registry = er.async_get(hass)
        assert registry.async_get_entity_id(domain, DOMAIN, unique_id) == entity_id

    granted_state = hass.states.get("sensor.housemind_devices_device_1_granted_power")
    runtime_state = hass.states.get("sensor.housemind_devices_device_1_runtime_today")
    decision_state = hass.states.get("sensor.housemind_devices_device_1_decision")
    force_state = hass.states.get("select.housemind_devices_device_1_force")
    assert granted_state is not None and float(granted_state.state) == 1000.0
    assert runtime_state is not None and float(runtime_state.state) == pytest.approx(0.0)
    assert decision_state is not None and decision_state.state == "ok"
    assert set(decision_state.attributes["options"]) == {reason.value for reason in Reason}
    assert force_state is not None and force_state.state == "auto"
    assert calls[-1] == ("homeassistant", "turn_on", "switch.device_1")

    device_registry = dr.async_get(hass)
    core_device = device_registry.async_get_device(identifiers={(DOMAIN, CORE_DEVICE_IDENTIFIER)})
    assert core_device is not None
    assert core_device.name == "House Mind"
    appliance_device = device_registry.async_get_device(identifiers={(DOMAIN, key)})
    assert appliance_device is not None
    assert appliance_device.name == "Device 1"
    plan_entity = hass.data["sensor"].get_entity("sensor.housemind_energy_plan")
    assert plan_entity is not None
    assert plan_entity.has_entity_name is True
    assert plan_entity.translation_key == "plan"
    decision_entity = hass.data["sensor"].get_entity("sensor.housemind_devices_device_1_decision")
    assert decision_entity is not None
    assert decision_entity.has_entity_name is True
    assert decision_entity.translation_key == "decision"
    force_entity = hass.data["select"].get_entity("select.housemind_devices_device_1_force")
    assert force_entity is not None
    assert force_entity.has_entity_name is True
    assert force_entity.translation_key == "force"
    assert EnergyPlanSensor._attr_unrecorded_attributes == frozenset({"consumers", "sources"})
    assert plan_state.attributes["friendly_name"] == "House Mind Energy plan"
    assert decision_state.attributes["friendly_name"] == "Device 1 Decision"

    force_entity_id = "select.housemind_devices_device_1_force"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": force_entity_id, "option": "on"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(force_entity_id).state == "on"
    coordinator = hass.data[DOMAIN].coordinator
    assert coordinator.get_device_state(key).override.value == "on"
    assert hass.data[DOMAIN].storage.state["devices"][key]["override_until"] is not None
    forced_plan = hass.states.get("sensor.housemind_energy_plan")
    assert forced_plan is not None
    assert forced_plan.attributes["consumers"][0]["flexibility"] == "forced"

    hass.states.async_set("switch.device_1", "on")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    calls.clear()
    module = coordinator.devices_module
    assert module is not None
    module._states[key] = replace(module._states[key], last_command_at=None)
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": force_entity_id, "option": "off"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(force_entity_id).state == "off"
    assert calls == [("homeassistant", "turn_off", "switch.device_1")]

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": force_entity_id, "option": "auto"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(force_entity_id).state == "auto"

    entity = hass.data["select"].get_entity(force_entity_id)
    assert entity is not None
    with pytest.raises(ValueError):
        await entity.async_select_option("invalid")


async def test_select_force_after_device_removed(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    hass.states.async_set("switch.device_1", "off")
    _put_config(
        hass_storage,
        {
            "energy": {},
            "modules": {"devices": {"devices": {"device_1": GOOD_DEVICE}}},
        },
    )
    await _setup(hass)
    coordinator = hass.data[DOMAIN].coordinator
    force_entity_id = "select.housemind_devices_device_1_force"
    entity = hass.data["select"].get_entity(force_entity_id)
    assert entity is not None
    await coordinator.async_remove_device("device_1")
    await hass.async_block_till_done()
    await entity.async_select_option("on")


async def test_hot_add_and_remove_devices_with_registry_cleanup(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    _set_energy_states(hass)
    hass.states.async_set("switch.device_1", "off")
    hass.states.async_set("switch.device_2", "off")
    hass.states.async_set("switch.device_3", "off")
    _put_config(
        hass_storage,
        {
            "energy": ENERGY,
            "modules": {"devices": {"devices": {"device_1": GOOD_DEVICE}}},
        },
    )
    await _setup(hass)
    coordinator = hass.data[DOMAIN].coordinator

    added = await coordinator.async_add_device("device_2", SECOND_DEVICE)
    await hass.async_block_till_done()
    assert added["key"] == "device_2"
    device_registry = dr.async_get(hass)
    device_two = device_registry.async_get_device(identifiers={(DOMAIN, "device_2")})
    assert device_two is not None
    assert device_two.name == "Device 2"
    await coordinator.async_update_device("device_2", {"name": "Device Two"})
    await hass.async_block_till_done()
    device_two = device_registry.async_get_device(identifiers={(DOMAIN, "device_2")})
    assert device_two is not None
    assert device_two.name == "Device Two"
    for suffix, domain in (
        ("granted_power", "sensor"),
        ("runtime_today", "sensor"),
        ("decision", "sensor"),
        ("force", "select"),
    ):
        assert hass.states.get(f"{domain}.{ids.device_unique_id('device_2', suffix)}") is not None

    assert await coordinator.async_add_device(
        "device_3",
        {
            "name": "Device 3",
            "entity_id": "switch.device_3",
            "power_w": 100,
            "min_on_s": 0,
        },
    )
    await hass.async_block_till_done()
    plan_state = hass.states.get("sensor.housemind_energy_plan")
    assert plan_state is not None
    assert plan_state.state == "3"
    keys = [consumer["key"] for consumer in plan_state.attributes["consumers"]]
    assert keys == ["device_1", "device_2", "device_3"]

    registry = er.async_get(hass)
    await coordinator.async_remove_device("device_2")
    await hass.async_block_till_done()
    for suffix, domain in (
        ("granted_power", "sensor"),
        ("runtime_today", "sensor"),
        ("decision", "sensor"),
        ("force", "select"),
    ):
        unique_id = ids.device_unique_id("device_2", suffix)
        assert registry.async_get_entity_id(domain, DOMAIN, unique_id) is None
        assert hass.states.get(f"{domain}.{unique_id}") is None
        # Other consumers keep their entities.
        assert hass.states.get(f"{domain}.{ids.device_unique_id('device_1', suffix)}") is not None
        assert hass.states.get(f"{domain}.{ids.device_unique_id('device_3', suffix)}") is not None
    assert hass.states.get("sensor.housemind_energy_plan").attributes["consumers"][0]["key"] == (
        "device_1"
    )
    device_registry = dr.async_get(hass)
    assert device_registry.async_get_device(identifiers={(DOMAIN, "device_2")}) is None
    assert device_registry.async_get_device(identifiers={(DOMAIN, "device_1")}) is not None


async def test_invalid_device_is_dropped_and_rest_kept(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    hass.states.async_set("switch.device_1", "off")
    _put_config(
        hass_storage,
        {
            "energy": {},
            "modules": {
                "devices": {
                    "devices": {
                        "device_1": GOOD_DEVICE,
                        "broken": {
                            "name": "Broken",
                            "entity_id": "sensor.example_solar",
                            "power_w": 100,
                        },
                    }
                }
            },
        },
    )
    with caplog.at_level(logging.WARNING):
        await _setup(hass)
    assert "Ignoring invalid device configuration for key broken" in caplog.text
    assert hass.states.get("sensor.housemind_devices_device_1_granted_power") is not None
    assert hass.states.get("sensor.housemind_devices_broken_granted_power") is None


async def test_v1_config_migration_full_setup(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    hass.states.async_set("switch.device_1", "off")
    _put_config(
        hass_storage,
        {
            "energy": {},
            "devices": [{"key": "device_1", **GOOD_DEVICE}],
        },
        version=1,
    )
    await _setup(hass)
    assert hass.states.get("sensor.housemind_devices_device_1_granted_power") is not None
    assert hass_storage["housemind"]["version"] == 2
    assert "device_1" in hass_storage["housemind"]["data"]["modules"]["devices"]["devices"]


async def test_persisted_runtime_and_override_survive_reload(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    hass.states.async_set("switch.device_1", "off")
    hass.services.async_register("homeassistant", "turn_on", lambda call: None)
    base_minute = dt_util.utcnow().replace(second=0, microsecond=0) - timedelta(minutes=30)
    buckets = [
        {
            "minute": (base_minute + timedelta(minutes=index)).isoformat(),
            "seconds": 60.0,
        }
        for index in range(30)
    ]
    _put_config(
        hass_storage,
        {
            "energy": {},
            "modules": {"devices": {"devices": {"device_1": GOOD_DEVICE}}},
        },
    )
    _put_state(
        hass_storage,
        {
            "devices": {
                "device_1": {
                    "runtime_24h_s": 1800.0,
                    "runtime_buckets": buckets,
                    "segments": [],
                    "override": "on",
                    "override_until": (dt_util.utcnow() + timedelta(hours=1)).isoformat(),
                    "manual_grace_until": None,
                    "last_command_at": None,
                    "last_commanded_on": None,
                }
            }
        },
    )
    entry = await _setup(hass)
    runtime_state = hass.states.get("sensor.housemind_devices_device_1_runtime_today")
    force_state = hass.states.get("select.housemind_devices_device_1_force")
    assert runtime_state is not None and float(runtime_state.state) == 1800.0
    assert force_state is not None and force_state.state == "on"
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert "devices" in hass_storage["housemind_state"]["data"]


async def test_card_helper_registers_only_existing_bundle(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[Any] = []

    async def fake_register(configs: Any) -> None:
        calls.append(list(configs))

    hass.http = SimpleNamespace(async_register_static_paths=fake_register)  # type: ignore[assignment]
    missing = tmp_path / "missing.js"
    assert await async_register_card(hass, missing) is False
    assert calls == []

    bundle = tmp_path / "housemind-card.js"
    bundle.write_text("console.log('card');", encoding="utf-8")
    assert await async_register_card(hass, bundle) is True
    assert len(calls) == 1
    config = calls[0][0]
    assert config.url_path == CARD_URL_PATH
    assert config.path == str(bundle)
    assert config.cache_headers is False
    assert await async_register_card(hass, bundle) is False
    assert len(calls) == 1

    hass.data.pop("housemind_card_registered")
    hass.http = None  # type: ignore[assignment]
    with caplog.at_level(logging.WARNING):
        assert await async_register_card(hass, bundle) is False
    assert "card bundle not served" in caplog.text

    monkeypatch.setattr(
        "custom_components.housemind.ha.card.Path",
        lambda *args, **kwargs: tmp_path / "frontend" / "housemind-card.js",
    )
    assert card_path().name == "housemind-card.js"


async def test_card_is_registered_at_setup_when_present(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = tmp_path / "housemind-card.js"
    bundle.write_text("console.log('card');", encoding="utf-8")
    monkeypatch.setattr("custom_components.housemind.ha.card.card_path", lambda: bundle)
    await _setup(hass)
    assert hass.data.get("housemind_card_registered") is True
    assert "lovelace" not in hass.config.components


async def test_card_is_not_registered_at_setup_when_missing(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "custom_components.housemind.ha.card.card_path",
        lambda: tmp_path / "missing.js",
    )
    await _setup(hass)
    assert not hass.data.get("housemind_card_registered")
    assert "lovelace" not in hass.config.components


async def test_invalid_device_entities_removed_from_registry_at_load(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = er.async_get(hass)
    for suffix, domain in (
        ("granted_power", "sensor"),
        ("runtime_today", "sensor"),
        ("decision", "sensor"),
        ("force", "select"),
    ):
        unique_id = ids.device_unique_id("orphan", suffix)
        registry.async_get_or_create(
            domain,
            DOMAIN,
            unique_id,
            suggested_object_id=unique_id,
        )
    registry.async_get_or_create(
        "sensor",
        "other_domain",
        "other_unique",
        suggested_object_id="other",
    )
    hass.states.async_set("switch.device_1", "off")
    _put_config(
        hass_storage,
        {
            "energy": {},
            "modules": {
                "devices": {
                    "devices": {
                        "device_1": GOOD_DEVICE,
                        "orphan": {
                            "name": "Broken",
                            "entity_id": "sensor.not_controllable",
                            "power_w": 100,
                        },
                    }
                }
            },
        },
    )
    with caplog.at_level(logging.WARNING):
        await _setup(hass)
    assert "Ignoring invalid device configuration for key orphan" in caplog.text
    for suffix, domain in (
        ("granted_power", "sensor"),
        ("runtime_today", "sensor"),
        ("decision", "sensor"),
        ("force", "select"),
    ):
        assert (
            registry.async_get_entity_id(domain, DOMAIN, ids.device_unique_id("orphan", suffix))
            is None
        )
    assert registry.async_get_entity_id("sensor", "other_domain", "other_unique") is not None
    assert hass.states.get("sensor.housemind_devices_device_1_granted_power") is not None
