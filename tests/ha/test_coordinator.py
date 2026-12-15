"""Coordinator cycle, plan contract and module isolation tests."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.housemind.const import DOMAIN
from custom_components.housemind.core.allocator import Arbiter
from custom_components.housemind.core.contract import Demand, Grant
from custom_components.housemind.ha.coordinator import (
    SIGNAL_DEVICES_CHANGED,
    HousemindCoordinator,
)
from custom_components.housemind.ha.storage import HousemindStorage
from custom_components.housemind.modules.devices.adapters import DevicesModule
from tests.fake_module import make_demand


def _energy_entities(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.example_solar", "3000")
    hass.states.async_set("sensor.example_load", "0")
    hass.states.async_set("sensor.example_grid", "0")
    hass.states.async_set("sensor.example_battery", "0")
    hass.states.async_set("sensor.example_soc", "60")


async def _setup(
    hass: HomeAssistant,
    energy: dict[str, Any] | None = None,
    devices: dict[str, Any] | None = None,
) -> tuple[HousemindCoordinator, HousemindStorage, DevicesModule]:
    storage = HousemindStorage(hass)
    await storage.async_load()
    storage.config = {
        "energy": energy or {},
        "modules": {"devices": {"devices": devices or {}}},
    }
    module = DevicesModule()
    module.bind_storage(storage)
    await module.async_setup(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    coordinator = HousemindCoordinator(hass, entry, storage, Arbiter(), [module])
    return coordinator, storage, module


async def test_cycle_publishes_plan_contract_and_sources(hass: HomeAssistant) -> None:
    _energy_entities(hass)
    energy = {
        "solar_power": "sensor.example_solar",
        "load_power": "sensor.example_load",
        "grid_power": "sensor.example_grid",
        "battery_power": "sensor.example_battery",
        "battery_soc": "sensor.example_soc",
        "margin_w": 100,
        "max_age_s": 30,
    }
    devices = {
        "device_1": {
            "name": "Device 1",
            "entity_id": "switch.device_1",
            "power_w": 1200,
            "priority": 10,
        }
    }
    hass.states.async_set("switch.device_1", "off")
    coordinator, storage, _ = await _setup(hass, energy, devices)
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    plan = coordinator.plan_attributes
    assert set(plan) == {
        "consumers",
        "available_w",
        "granted_w",
        "budget_valid",
        "budget_reason",
        "sources",
        "unavailable_sources",
        "safety_stop_after_s",
    }
    assert plan["available_w"] == 2900.0
    assert plan["budget_valid"] is True
    assert plan["budget_reason"] is None
    assert plan["safety_stop_after_s"] == 30.0
    assert plan["granted_w"] == 1200.0
    assert coordinator.granted_count == 1
    assert plan["sources"] == {
        "solar_w": 3000.0,
        "load_w": 0.0,
        "grid_w": 0.0,
        "battery_w": 0.0,
        "battery_soc": 60.0,
    }
    assert plan["unavailable_sources"] == []
    assert plan["consumers"] == [
        {
            "module": "devices",
            "key": "device_1",
            "name": "Device 1",
            "priority": 10,
            "flexibility": "preemptible",
            "power_w": 1200.0,
            "granted": True,
            "reason": "ok",
            "reserved_w": 1200.0,
            "preempted_by": None,
        }
    ]
    assert set(plan["consumers"][0]) == {
        "module",
        "key",
        "name",
        "priority",
        "flexibility",
        "power_w",
        "granted",
        "reason",
        "reserved_w",
        "preempted_by",
    }
    assert storage.state["devices"]["device_1"]["runtime_24h_s"] == 0.0


async def test_cycle_without_configuration_grants_nothing(hass: HomeAssistant) -> None:
    coordinator, _, _ = await _setup(hass)
    await coordinator.async_refresh()
    plan = coordinator.plan_attributes
    assert plan["consumers"] == []
    assert plan["budget_valid"] is False
    assert plan["budget_reason"] == "sensors_unavailable"
    assert plan["available_w"] == 0.0
    assert plan["granted_w"] == 0.0
    assert plan["sources"] == {
        "solar_w": None,
        "load_w": None,
        "grid_w": None,
        "battery_w": None,
        "battery_soc": None,
    }
    assert plan["unavailable_sources"] == ["solar", "load", "grid", "battery"]
    assert coordinator.granted_count == 0


async def test_cycle_invalid_budget_is_fail_safe(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    _energy_entities(hass)
    hass.states.async_set("switch.device_1", "on")
    energy = {
        "solar_power": "sensor.example_solar",
        "load_power": "sensor.example_load",
        "max_age_s": 30,
        "fail_safe": True,
    }
    devices = {
        "device_1": {
            "name": "Device 1",
            "entity_id": "switch.device_1",
            "power_w": 1200,
            "min_on_s": 0,
        }
    }
    coordinator, _, _ = await _setup(hass, energy, devices)
    future = dt_util.utcnow() + timedelta(seconds=120)
    monkeypatch.setattr("homeassistant.util.dt.utcnow", lambda: future)
    await coordinator.async_refresh()
    plan = coordinator.plan_attributes
    assert plan["budget_valid"] is False
    assert plan["budget_reason"] == "sensors_unavailable"
    assert plan["sources"]["solar_w"] is None
    assert plan["consumers"][0]["granted"] is False
    assert plan["consumers"][0]["reason"] == "sensors_unavailable"
    assert plan["granted_w"] == 0.0


async def test_cycle_preemption_publishes_preempted_by_name(hass: HomeAssistant) -> None:
    _energy_entities(hass)
    hass.states.async_set("sensor.example_solar", "1100")
    hass.states.async_set("sensor.example_load", "1000")
    hass.states.async_set("switch.device_low", "on")
    hass.states.async_set("switch.device_high", "off")
    energy = {
        "solar_power": "sensor.example_solar",
        "load_power": "sensor.example_load",
        "margin_w": 100,
    }
    devices = {
        "device_low": {
            "name": "Device Low",
            "entity_id": "switch.device_low",
            "power_w": 1000,
            "priority": 50,
            "min_on_s": 0,
            "min_off_s": 0,
        },
        "device_high": {
            "name": "Device High",
            "entity_id": "switch.device_high",
            "power_w": 1000,
            "priority": 1,
            "min_on_s": 0,
            "min_off_s": 0,
        },
    }
    coordinator, _, _ = await _setup(hass, energy, devices)
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    plan = coordinator.plan_attributes
    consumers = {consumer["key"]: consumer for consumer in plan["consumers"]}
    assert [c["key"] for c in plan["consumers"]] == ["device_high", "device_low"]
    assert consumers["device_high"]["granted"] is True
    assert consumers["device_low"]["granted"] is False
    assert consumers["device_low"]["reason"] == "preempted"
    assert consumers["device_low"]["preempted_by"] == "Device High"
    assert consumers["device_high"]["flexibility"] == "preemptible"
    assert consumers["device_high"]["power_w"] == 1000.0
    assert consumers["device_low"]["power_w"] == 1000.0
    assert plan["granted_w"] == 1000.0
    assert coordinator.granted_count == 1


async def test_first_cycle_has_no_burst(hass: HomeAssistant) -> None:
    _energy_entities(hass)
    hass.states.async_set("switch.device_1", "off")
    hass.states.async_set("switch.device_2", "off")
    energy = {
        "solar_power": "sensor.example_solar",
        "load_power": "sensor.example_load",
        "margin_w": 0,
    }
    devices = {
        "device_1": {
            "name": "Device 1",
            "entity_id": "switch.device_1",
            "power_w": 1000,
            "priority": 10,
            "min_on_s": 0,
        },
        "device_2": {
            "name": "Device 2",
            "entity_id": "switch.device_2",
            "power_w": 1000,
            "priority": 20,
            "min_on_s": 0,
        },
    }
    coordinator, _, _ = await _setup(hass, energy, devices)
    await coordinator.async_refresh()
    first = {c["key"]: c for c in coordinator.plan_attributes["consumers"]}
    assert sum(1 for c in first.values() if c["granted"]) == 1
    await coordinator.async_refresh()
    second = {c["key"]: c for c in coordinator.plan_attributes["consumers"]}
    assert sum(1 for c in second.values() if c["granted"]) == 2


async def test_module_errors_do_not_stop_other_modules(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _energy_entities(hass)
    storage = HousemindStorage(hass)
    await storage.async_load()
    storage.config = {
        "energy": {
            "solar_power": "sensor.example_solar",
            "load_power": "sensor.example_load",
            "margin_w": 0,
        },
        "modules": {},
    }
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)

    class HealthyModule:
        module_id = "healthy"
        interval_s = 10.0

        async def async_setup(self, host: object) -> None:
            del host

        async def async_unload(self) -> None:
            return None

        def declare(self, now: datetime) -> list[Demand]:
            return [make_demand("ok_device", "healthy", power_w=500.0, declared_at=now)]

        def apply(self, grants: list[Grant], now: datetime) -> None:
            del grants, now

    class BrokenModule(HealthyModule):
        module_id = "broken"

        def prepare(self, now: datetime) -> None:
            del now
            raise RuntimeError("prepare failed")

        def active_power_w(self, now: datetime) -> float:
            del now
            raise RuntimeError("active power failed")

        def declare(self, now: datetime) -> list[Demand]:
            del now
            raise RuntimeError("declare failed")

        def apply(self, grants: list[Grant], now: datetime) -> None:
            del grants, now
            raise RuntimeError("apply failed")

        def plan_metadata(self) -> dict[str, dict[str, object]]:
            raise RuntimeError("metadata failed")

    class AsyncModule(HealthyModule):
        module_id = "async_mod"
        prepared = 0

        async def prepare(self, now: datetime) -> None:
            del now
            AsyncModule.prepared += 1
            await hass.async_block_till_done()

        async def active_power_w(self, now: datetime) -> float:
            del now
            return 0.0

        def plan_metadata(self) -> object:
            return ["not-a-dict"]

        def declare(self, now: datetime) -> list[Demand]:
            return []

    modules: list[Any] = [HealthyModule(), BrokenModule(), AsyncModule()]
    coordinator = HousemindCoordinator(hass, entry, storage, Arbiter(), modules)
    with caplog.at_level(logging.ERROR):
        await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert AsyncModule.prepared == 1
    plan = coordinator.plan_attributes
    assert len(plan["consumers"]) == 1
    assert plan["consumers"][0]["key"] == "ok_device"
    assert plan["consumers"][0]["granted"] is True
    base_errors = [record.message for record in caplog.records if record.levelno >= logging.ERROR]
    assert base_errors
    assert any(
        "prepare failed" in message or "failed to prepare" in message for message in base_errors
    )
    assert any("failed to declare" in message for message in base_errors)
    assert any("failed to apply" in message for message in base_errors)
    assert any("failed to report active power" in message for message in base_errors)
    assert any("failed to report metadata" in message for message in base_errors)


async def test_coordinator_device_and_energy_mutations(
    hass: HomeAssistant,
) -> None:
    _energy_entities(hass)
    hass.states.async_set("switch.device_new", "off")
    coordinator, storage, module = await _setup(hass)
    signals: list[object] = []
    unsub = async_dispatcher_connect(hass, SIGNAL_DEVICES_CHANGED, lambda: signals.append(1))
    try:
        result = await coordinator.async_add_device(
            "device_new",
            {
                "name": "Device New",
                "entity_id": "switch.device_new",
                "power_w": 800,
                "priority": 5,
            },
        )
        await hass.async_block_till_done()
    finally:
        unsub()
    assert result["key"] == "device_new"
    assert signals == [1]
    assert storage.config["modules"]["devices"]["devices"]["device_new"]["name"] == "Device New"
    assert coordinator.device_keys() == ["device_new"]
    assert coordinator.get_device_settings("device_new") is not None
    assert coordinator.get_device_state("device_new") is not None
    assert coordinator.get_device_grant("device_new") is not None
    assert coordinator.get_device_grant("missing") is None

    updated = await coordinator.async_update_device("device_new", {"priority": 7})
    assert updated["priority"] == 7
    with pytest.raises(KeyError):
        await coordinator.async_update_device("missing", {"priority": 1})

    await coordinator.async_set_override("device_new", "on")
    assert coordinator.get_device_state("device_new").override.value == "on"
    with pytest.raises(KeyError):
        await coordinator.async_set_override("missing", "on")

    settings = await coordinator.async_update_energy({"margin_w": 25, "fail_safe": False})
    assert settings.config.margin_w == 25.0
    assert settings.config.fail_safe is False
    assert storage.config["energy"]["margin_w"] == 25.0
    assert coordinator.energy_settings is settings

    await coordinator.async_remove_device("device_new")
    assert module.get_settings("device_new") is None
    assert coordinator.device_keys() == []
    with pytest.raises(KeyError):
        await coordinator.async_remove_device("missing")


async def test_coordinator_without_devices_module(hass: HomeAssistant) -> None:
    storage = HousemindStorage(hass)
    await storage.async_load()
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    coordinator = HousemindCoordinator(hass, entry, storage, Arbiter(), [])
    assert coordinator.devices_module is None
    assert coordinator.device_keys() == []
    assert coordinator.get_device_settings("x") is None
    assert coordinator.get_device_state("x") is None
    assert coordinator.get_device_grant("x") is None
    assert coordinator.plan_attributes == {}
    assert coordinator.granted_count == 0
    with pytest.raises(RuntimeError):
        await coordinator.async_add_device("x", {})
    with pytest.raises(RuntimeError):
        await coordinator.async_update_device("x", {})
    with pytest.raises(RuntimeError):
        await coordinator.async_remove_device("x")
    with pytest.raises(RuntimeError):
        await coordinator.async_set_override("x", "on")


async def test_coordinator_plan_fallback_metadata(hass: HomeAssistant) -> None:
    _energy_entities(hass)
    hass.states.async_set("switch.device_1", "off")
    coordinator, _, _ = await _setup(
        hass,
        {"solar_power": "sensor.example_solar", "load_power": "sensor.example_load"},
        {"device_1": {"name": "Device 1", "entity_id": "switch.device_1", "power_w": 100}},
    )
    module = coordinator.devices_module
    assert module is not None
    module.plan_metadata = lambda: {
        "device_1": {"name": 123, "priority": "high"},
    }  # type: ignore[method-assign]
    await coordinator.async_refresh()
    consumer = coordinator.plan_attributes["consumers"][0]
    assert consumer["name"] == "device_1"
    assert consumer["priority"] == 50
    assert consumer["flexibility"] == "preemptible"
    assert consumer["power_w"] == 0.0
