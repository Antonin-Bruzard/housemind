"""Devices adapter tests: config, state, module behavior (A12, A21, S4, S5)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.housemind.core.contract import Flexibility, Grant, Reason
from custom_components.housemind.core.validation import ValidationError
from custom_components.housemind.ha.storage import HousemindStorage
from custom_components.housemind.modules.devices.adapters import (
    FORCE_MAX_S,
    MAX_DEVICES,
    STATE_SAVE_INTERVAL_S,
    DeviceSettings,
    DevicesModule,
    parse_device_entry,
    parse_device_state,
    parse_devices_section,
    parse_devices_section_with_invalid,
    serialize_device,
    serialize_device_state,
)
from custom_components.housemind.modules.devices.logic import (
    DeviceState,
    Override,
    RuntimeBucket,
    RuntimeSegment,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

VALID_RAW: dict[str, Any] = {
    "name": "Device 1",
    "entity_id": "switch.device_1",
    "power_w": 1200,
}


async def _make_module(
    hass: HomeAssistant,
    devices: dict[str, Any] | None = None,
    states: dict[str, Any] | None = None,
    energy: dict[str, Any] | None = None,
) -> tuple[DevicesModule, HousemindStorage]:
    storage = HousemindStorage(hass)
    await storage.async_load()
    storage.config = {
        "energy": energy or {},
        "modules": {"devices": {"devices": devices or {}}},
    }
    if states is not None:
        storage.state = {"devices": states}
    module = DevicesModule()
    module.bind_storage(storage)
    await module.async_setup(hass)
    return module, storage


def test_parse_and_serialize_device_entry_defaults() -> None:
    settings = parse_device_entry("device_1", VALID_RAW)
    assert settings.name == "Device 1"
    config = settings.config
    assert config.key == "device_1"
    assert config.entity_id == "switch.device_1"
    assert config.power_w == 1200.0
    assert config.priority == 50
    assert config.min_on_s == 60
    assert config.min_off_s == 60
    assert config.hysteresis_w == 0.0
    assert config.base_flexibility is Flexibility.PREEMPTIBLE
    assert config.hc_fallback is True
    assert config.min_runtime_24h_s == 0
    assert config.manual_grace_s == 900
    assert settings.measured_power_entity is None
    data = serialize_device(settings)
    assert data["name"] == "Device 1"
    assert data["base_flexibility"] == "preemptible"
    assert parse_device_entry("device_1", data) == settings


def test_parse_device_entry_custom_fields_and_trimmed_name() -> None:
    raw = {
        **VALID_RAW,
        "name": "  Device 1  ",
        "measured_power_entity": "sensor.device_1_power",
        "priority": 1,
        "min_on_s": 0,
        "min_off_s": 30,
        "hysteresis_w": 10.5,
        "base_flexibility": "protected",
        "hc_fallback": False,
        "min_runtime_24h_s": 3600,
        "manual_grace_s": 0,
    }
    settings = parse_device_entry("device_1", raw)
    assert settings.name == "Device 1"
    assert settings.measured_power_entity == "sensor.device_1_power"
    assert settings.config.priority == 1
    assert settings.config.base_flexibility is Flexibility.PROTECTED
    assert settings.config.hc_fallback is False
    assert settings.config.min_runtime_24h_s == 3600
    assert settings.config.manual_grace_s == 0


@pytest.mark.parametrize(
    ("key", "raw"),
    [
        ("BAD", VALID_RAW),
        ("device_1", "not-a-dict"),
        ("device_1", {**VALID_RAW, "name": ""}),
        ("device_1", {**VALID_RAW, "name": "x" * 101}),
        ("device_1", {**VALID_RAW, "name": 3}),
        ("device_1", {**VALID_RAW, "entity_id": "sensor.device_1"}),
        ("device_1", {**VALID_RAW, "entity_id": "invalid"}),
        ("device_1", {**VALID_RAW, "measured_power_entity": "switch.device_1"}),
        ("device_1", {**VALID_RAW, "measured_power_entity": 1}),
        ("device_1", {k: v for k, v in VALID_RAW.items() if k != "power_w"}),
        ("device_1", {**VALID_RAW, "power_w": True}),
        ("device_1", {**VALID_RAW, "power_w": "1200"}),
        ("device_1", {**VALID_RAW, "power_w": float("nan")}),
        ("device_1", {**VALID_RAW, "priority": 0}),
        ("device_1", {**VALID_RAW, "priority": 101}),
        ("device_1", {**VALID_RAW, "base_flexibility": "bogus"}),
        ("device_1", {**VALID_RAW, "base_flexibility": 1}),
        ("device_1", {**VALID_RAW, "hc_fallback": 1}),
        ("device_1", {**VALID_RAW, "min_runtime_24h_s": 86401}),
        ("device_1", {**VALID_RAW, "manual_grace_s": 604801}),
    ],
)
def test_parse_device_entry_rejects_invalid(key: str, raw: Any) -> None:
    with pytest.raises(ValidationError):
        parse_device_entry(key, raw)


def test_parse_devices_section_element_by_element(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        result = parse_devices_section(
            {
                "devices": {
                    "good": VALID_RAW,
                    "bad": {**VALID_RAW, "entity_id": "sensor.nope"},
                }
            }
        )
    assert set(result) == {"good"}
    assert "Ignoring invalid device configuration for key bad" in caplog.text


def test_parse_devices_section_edge_shapes(caplog: pytest.LogCaptureFixture) -> None:
    assert parse_devices_section(None) == {}
    assert parse_devices_section({"devices": None}) == {}
    with caplog.at_level(logging.WARNING):
        assert parse_devices_section(["bad"]) == {}
        assert parse_devices_section({"devices": ["bad"]}) == {}
    assert caplog.text.count("Resetting invalid devices configuration section") == 2
    assert parse_device_entry("k" * 64, VALID_RAW).config.key == "k" * 64


def test_state_serialization_round_trip() -> None:
    state = DeviceState(
        is_on=True,
        runtime_24h_s=120.0,
        runtime_buckets=(RuntimeBucket(NOW.replace(second=0), 30.0),),
        runtime_segments=(RuntimeSegment(NOW),),
        override=Override.ON,
        manual_grace_until=NOW + timedelta(minutes=5),
        last_command_at=NOW - timedelta(seconds=5),
        last_commanded_on=False,
    )
    until = NOW + timedelta(hours=24)
    raw = serialize_device_state(state, until)
    assert raw["override_until"] == until.isoformat()
    parsed = parse_device_state(raw)
    assert parsed.is_on is True
    assert parsed.runtime_24h_s == 120.0
    assert parsed.runtime_buckets == state.runtime_buckets
    assert parsed.runtime_segments == state.runtime_segments
    assert parsed.override is Override.ON
    assert parsed.manual_grace_until == state.manual_grace_until
    assert parsed.last_command_at == state.last_command_at
    assert parsed.last_commanded_on is False


@pytest.mark.parametrize(
    "raw",
    [
        "bad",
        {"runtime_buckets": "bad"},
        {"runtime_buckets": ["bad"]},
        {"runtime_buckets": [{"minute": "2026-01-15T12:00:00", "seconds": 1}]},
        {"runtime_buckets": [{"minute": NOW.isoformat(), "seconds": True}]},
        {"runtime_buckets": [{"minute": NOW.isoformat(), "seconds": 0}]},
        {"runtime_buckets": [{"minute": NOW.isoformat(), "seconds": 61}]},
        {"segments": "bad"},
        {"segments": [NOW.isoformat(), NOW.isoformat()]},
        {"segments": ["2026-01-15T12:00:00"]},
        {"override": 1},
        {"override": "bogus"},
        {"last_commanded_on": "yes"},
        {"runtime_24h_s": True},
        {"runtime_24h_s": "12"},
        {"runtime_24h_s": float("nan")},
        {"runtime_24h_s": 86401},
        {"manual_grace_until": "bad"},
        {"last_command_at": "bad"},
        {"override_until": "bad"},
        {"runtime_24h_s": 10, "segments": None},
    ],
)
def test_parse_device_state_rejects_corrupt(raw: Any) -> None:
    with pytest.raises((ValidationError, ValueError)):
        parse_device_state(raw)


async def test_setup_is_element_by_element_and_drops_invalid(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    devices = {
        "good": {**VALID_RAW, "entity_id": "switch.device_1"},
        "bad_config": {**VALID_RAW, "entity_id": "switch.device_2", "priority": 999},
        "bad_state": {**VALID_RAW, "entity_id": "switch.device_3"},
    }
    states = {
        "good": {"runtime_24h_s": 15.0, "override": "auto"},
        "bad_state": {"runtime_24h_s": "corrupt"},
    }
    with caplog.at_level(logging.WARNING):
        module, storage = await _make_module(hass, devices, states)
    assert module.device_keys() == ["good", "bad_state"]
    assert module.get_state("good").runtime_24h_s == 15.0
    assert module.get_state("bad_state") == DeviceState()
    assert "Ignoring invalid device configuration for key bad_config" in caplog.text
    assert "Resetting invalid persisted state for device key bad_state" in caplog.text
    section = storage.config["modules"]["devices"]["devices"]
    assert set(section) == {"good", "bad_state"}
    assert set(storage.state["devices"]) == {"good", "bad_state"}


async def test_setup_invalid_state_section_and_missing_storage(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    storage = HousemindStorage(hass)
    await storage.async_load()
    storage.config = {"energy": {}, "modules": {"devices": {"devices": {"good": VALID_RAW}}}}
    storage.state = {"devices": ["bad"]}
    module = DevicesModule()
    module.bind_storage(storage)
    with caplog.at_level(logging.WARNING):
        await module.async_setup(hass)
    assert module.get_state("good") == DeviceState()
    assert "Resetting invalid device state section" in caplog.text

    unbound = DevicesModule()
    with pytest.raises(RuntimeError):
        await unbound.async_setup(hass)
    with pytest.raises(RuntimeError):
        unbound.add_device("device_1", VALID_RAW)
    with pytest.raises(RuntimeError):
        unbound.update_device("device_1", {})
    with pytest.raises(RuntimeError):
        unbound.remove_device("device_1")
    with pytest.raises(RuntimeError):
        unbound.set_override("device_1", "on")


async def test_prepare_opens_and_closes_runtime_segment(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.device_1", "off")
    module, storage = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(NOW)
    state = module.get_state("device_1")
    assert state is not None and state.is_on is False
    assert state.last_change_at == NOW
    assert state.runtime_segments == ()

    hass.states.async_set("switch.device_1", "on")
    module.prepare(NOW + timedelta(seconds=10))
    state = module.get_state("device_1")
    assert state is not None and state.is_on is True
    assert state.runtime_segments == (RuntimeSegment(NOW + timedelta(seconds=10)),)

    hass.states.async_set("switch.device_1", "off")
    module.prepare(NOW + timedelta(seconds=130))
    state = module.get_state("device_1")
    assert state is not None and state.is_on is False
    assert state.runtime_segments == ()
    assert state.runtime_buckets
    assert 119.0 <= state.runtime_24h_s <= 121.0
    assert storage.state["devices"]["device_1"]["segments"] == []


async def test_prepare_closes_persisted_open_segment_when_observed_off(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set("switch.device_1", "off")
    start = NOW - timedelta(hours=1)
    persisted = serialize_device_state(
        DeviceState(is_on=True, runtime_segments=(RuntimeSegment(start),))
    )
    module, storage = await _make_module(hass, {"device_1": VALID_RAW}, {"device_1": persisted})
    assert module.get_state("device_1").is_on is True
    module.prepare(NOW)
    state = module.get_state("device_1")
    assert state is not None and state.is_on is False
    assert state.runtime_segments == ()
    assert 3599.0 <= state.runtime_24h_s <= 3601.0
    module.prepare(NOW + timedelta(hours=2))
    later = module.get_state("device_1")
    assert later is not None and later.runtime_24h_s == pytest.approx(state.runtime_24h_s)
    assert storage.state["devices"]["device_1"]["segments"] == []


async def test_prepare_invalid_runtime_state_resets(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    hass.states.async_set("switch.device_1", "on")
    module, _ = await _make_module(hass, {"device_1": VALID_RAW})
    module._states["device_1"] = object()  # type: ignore[assignment]
    with caplog.at_level(logging.WARNING):
        module.prepare(NOW)
    assert "Resetting invalid runtime state for device key device_1" in caplog.text
    state = module.get_state("device_1")
    assert state is not None and state.is_on is True


async def test_prepare_and_active_power_measured_power(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.device_1", "on")
    hass.states.async_set("sensor.device_1_power", "750.5")
    raw = {**VALID_RAW, "measured_power_entity": "sensor.device_1_power"}
    module, _ = await _make_module(hass, {"device_1": raw})
    now = dt_util.utcnow()
    module.prepare(now)
    state = module.get_state("device_1")
    assert state is not None and state.measured_power_w == 750.5
    assert module.active_power_w(now) == 750.5
    demand = module.declare(now)[0]
    assert demand.power_w == 750.5
    assert demand.active is True
    assert module.plan_metadata()["device_1"]["power_w"] == 750.5

    hass.states.async_set("sensor.device_1_power", "unavailable")
    module.prepare(now + timedelta(seconds=1))
    state = module.get_state("device_1")
    assert state is not None and state.measured_power_w is None
    assert module.active_power_w(now) == 1200.0

    hass.states.async_set("sensor.device_1_power", "nan")
    module.prepare(now + timedelta(seconds=2))
    assert module.get_state("device_1").measured_power_w is None

    module._states["device_1"] = DeviceState(is_on=False)
    assert module.active_power_w(now) == 0.0


async def test_prepare_measured_power_stale_and_missing(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.device_1", "on")
    hass.states.async_set("sensor.device_1_power", "500")
    raw = {**VALID_RAW, "measured_power_entity": "sensor.device_1_power"}
    module, _ = await _make_module(hass, {"device_1": raw})
    now = dt_util.utcnow()
    module.prepare(now + timedelta(seconds=120))
    assert module.get_state("device_1").measured_power_w is None
    assert (
        module._read_measured_power("sensor.device_1_power", now + timedelta(seconds=120)) is None
    )
    assert module._read_measured_power(None, now) is None
    assert module._read_measured_power("sensor.device_1_power", now) == 500.0


async def test_manual_action_grace_and_commanded_changes(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.device_1", "off")
    raw = {**VALID_RAW, "manual_grace_s": 300}
    module, _ = await _make_module(hass, {"device_1": raw})
    module.prepare(NOW)
    hass.states.async_set("switch.device_1", "on")
    module.prepare(NOW + timedelta(seconds=10))
    state = module.get_state("device_1")
    assert state is not None
    assert state.manual_grace_until == NOW + timedelta(seconds=310)

    module.prepare(NOW + timedelta(seconds=20))
    assert module.get_state("device_1").manual_grace_until == state.manual_grace_until

    # A commanded change within the settle window is not a manual action.
    hass.states.async_set("switch.device_1", "off")
    module.prepare(NOW + timedelta(seconds=30))
    module._states["device_1"] = DeviceState(
        is_on=False,
        last_change_at=NOW + timedelta(seconds=30),
        last_command_at=NOW + timedelta(seconds=35),
        last_commanded_on=True,
    )
    hass.states.async_set("switch.device_1", "on")
    module.prepare(NOW + timedelta(seconds=40))
    assert module.get_state("device_1").manual_grace_until is None

    # Grace disabled: no grace even on a manual change.
    hass.states.async_set("switch.device_1", "off")
    raw_no_grace = {**VALID_RAW, "manual_grace_s": 0}
    module2, _ = await _make_module(hass, {"device_1": raw_no_grace})
    hass.states.async_set("switch.device_1", "off")
    module2.prepare(NOW)
    hass.states.async_set("switch.device_1", "on")
    module2.prepare(NOW + timedelta(seconds=10))
    assert module2.get_state("device_1").manual_grace_until is None


async def test_declare_variants_and_offpeak(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.device_1", "off")
    hass.states.async_set("binary_sensor.example_offpeak", "on")
    raw = {**VALID_RAW, "min_runtime_24h_s": 3600}
    module, _ = await _make_module(
        hass,
        {"device_1": raw},
        energy={"offpeak_entity": "binary_sensor.example_offpeak"},
    )
    module.prepare(NOW)
    demand = module.declare(NOW)[0]
    assert demand.flexibility is Flexibility.FORCED
    assert demand.wants_power is True
    assert module.get_demand("device_1") == demand
    assert module.plan_metadata()["device_1"]["flexibility"] == "forced"

    module._states["device_1"] = DeviceState(
        is_on=True,
        runtime_segments=(RuntimeSegment(NOW),),
        override=Override.OFF,
    )
    module._override_until["device_1"] = NOW + timedelta(hours=1)
    demand = module.declare(NOW)[0]
    assert demand.flexibility is Flexibility.FORCED
    assert demand.wants_power is False

    module._states["device_1"] = DeviceState(
        is_on=True,
        runtime_segments=(RuntimeSegment(NOW),),
        override=Override.ON,
    )
    module._override_until["device_1"] = NOW + timedelta(hours=1)
    assert module.declare(NOW)[0].flexibility is Flexibility.FORCED

    module._states["device_1"] = DeviceState(
        is_on=True,
        runtime_segments=(RuntimeSegment(NOW),),
        manual_grace_until=NOW + timedelta(seconds=60),
    )
    grace_demand = module.declare(NOW)[0]
    assert grace_demand.flexibility is Flexibility.PROTECTED
    assert grace_demand.wants_power is True
    assert module.plan_metadata()["device_1"]["flexibility"] == "protected"

    # Quota reached -> off-peak no longer forces.
    module._states["device_1"] = DeviceState(
        is_on=False,
        last_change_at=NOW,
        runtime_24h_s=3600,
    )
    assert module.declare(NOW)[0].flexibility is Flexibility.PREEMPTIBLE

    # hc_fallback disabled -> off-peak ignored.
    module_no_hc, _ = await _make_module(
        hass,
        {"device_1": {**raw, "hc_fallback": False}},
        energy={"offpeak_entity": "binary_sensor.example_offpeak"},
    )
    module_no_hc.prepare(NOW)
    assert module_no_hc.declare(NOW)[0].flexibility is Flexibility.PREEMPTIBLE

    # Schedule and input_boolean domains also work; unknown/invalid do not.
    hass.states.async_set("schedule.example_offpeak", "on")
    hass.states.async_set("input_boolean.example_offpeak", "on")
    for entity_id in ("schedule.example_offpeak", "input_boolean.example_offpeak"):
        m, _ = await _make_module(
            hass,
            {"device_1": raw},
            energy={"offpeak_entity": entity_id},
        )
        assert m._offpeak_active() is True
    for entity_id in (
        "sensor.example_unknown",
        "binary_sensor.example_missing",
        "invalid",
    ):
        m, _ = await _make_module(
            hass,
            {"device_1": raw},
            energy={"offpeak_entity": entity_id},
        )
        assert m._offpeak_active() is False
    m, _ = await _make_module(hass, {"device_1": raw}, energy=[])
    assert m._offpeak_active() is False


async def test_declare_skips_invalid_demand(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    hass.states.async_set("switch.device_1", "off")
    module, _ = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(NOW)
    module._states["device_1"] = object()  # type: ignore[assignment]
    with caplog.at_level(logging.WARNING):
        assert module.declare(NOW) == []
    assert "Skipping invalid demand for device key device_1" in caplog.text
    assert module.get_demand("device_1") is None


async def test_apply_turns_on_and_off_through_homeassistant_service(
    hass: HomeAssistant,
) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []

    def record_turn_on(call: Any) -> None:
        calls.append(("homeassistant", call.service, dict(call.data)))

    def record_turn_off(call: Any) -> None:
        calls.append(("homeassistant", call.service, dict(call.data)))

    hass.services.async_register("homeassistant", "turn_on", record_turn_on)
    hass.services.async_register("homeassistant", "turn_off", record_turn_off)
    hass.states.async_set("switch.device_1", "off")
    module, storage = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(NOW)
    grant_on = Grant("device_1", True, Reason.OK, 1200.0)
    module.apply([grant_on], NOW)
    await hass.async_block_till_done()
    assert calls == [("homeassistant", "turn_on", {"entity_id": "switch.device_1"})]
    state = module.get_state("device_1")
    assert state is not None
    assert state.last_command_at == NOW
    assert state.last_commanded_on is True
    assert storage.state["devices"]["device_1"]["last_commanded_on"] is True

    # Recent command keeps the decision at NONE until the observed state settles.
    module.apply([grant_on], NOW + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert len(calls) == 1

    hass.states.async_set("switch.device_1", "on")
    module.prepare(NOW + timedelta(seconds=40))
    module.apply(
        [Grant("device_1", False, Reason.SENSORS_UNAVAILABLE)], NOW + timedelta(seconds=40)
    )
    await hass.async_block_till_done()
    assert calls[-1] == ("homeassistant", "turn_off", {"entity_id": "switch.device_1"})


async def test_apply_override_and_grace(hass: HomeAssistant) -> None:
    calls: list[tuple[str, str]] = []

    def record(call: Any) -> None:
        calls.append(("homeassistant", call.service))

    hass.services.async_register("homeassistant", "turn_on", record)
    hass.services.async_register("homeassistant", "turn_off", record)
    hass.states.async_set("switch.device_1", "off")
    module, _ = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(NOW)
    module.set_override("device_1", "on")
    module.apply([Grant("device_1", False, Reason.INSUFFICIENT_POWER)], NOW)
    await hass.async_block_till_done()
    assert calls == [("homeassistant", "turn_on")]
    module.prepare(NOW + timedelta(seconds=5))

    module.set_override("device_1", "off")
    module.apply([Grant("device_1", True, Reason.OK, 1200.0)], NOW + timedelta(seconds=60))
    await hass.async_block_till_done()
    # Observed state is still off, so forcing off agrees with the observed state.
    assert calls == [("homeassistant", "turn_on")]

    module.set_override("device_1", "auto")
    module._states["device_1"] = DeviceState(
        is_on=True,
        runtime_segments=(RuntimeSegment(NOW),),
        manual_grace_until=NOW + timedelta(minutes=5),
    )
    module.apply(
        [Grant("device_1", False, Reason.INSUFFICIENT_POWER)], NOW + timedelta(seconds=120)
    )
    await hass.async_block_till_done()
    assert calls == [("homeassistant", "turn_on")]


async def test_apply_invalid_grant_state_and_service_error(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.states.async_set("switch.device_1", "off")

    async def failing_call(*args: Any, **kwargs: Any) -> None:
        del args, kwargs
        raise RuntimeError("service failed")

    monkeypatch.setattr(type(hass.services), "async_call", failing_call)
    module, _ = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(NOW)
    with caplog.at_level(logging.WARNING):
        module.apply([Grant("device_1", "yes", Reason.OK)], NOW)  # type: ignore[arg-type]
    assert "Ignoring invalid grant for device key device_1" in caplog.text

    module._states["device_1"] = DeviceState(last_change_at=NOW)
    with caplog.at_level(logging.ERROR):
        module.apply([Grant("device_1", True, Reason.OK)], NOW)
        await hass.async_block_till_done()
    assert "Failed to call homeassistant.turn_on" in caplog.text

    # Unknown grants are ignored.
    module.apply([Grant("other", True, Reason.OK)], NOW)


async def test_apply_without_hass_and_unload(hass: HomeAssistant) -> None:
    module, storage = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(NOW)
    module.apply([], NOW)
    await module.async_unload()
    assert module._hass is None
    module.prepare(NOW)
    assert module.active_power_w(NOW) == 0.0
    assert module._offpeak_active() is False
    assert module._read_measured_power("sensor.device_1_power", NOW) is None
    module.apply([], NOW)
    storage.state["devices"]  # still readable


async def test_config_mutations_and_metadata(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.device_1", "off")
    module, storage = await _make_module(hass)
    settings = module.add_device("device_1", VALID_RAW)
    assert isinstance(settings, DeviceSettings)
    assert "device_1" in storage.config["modules"]["devices"]["devices"]
    assert "device_1" in storage.state["devices"]
    with pytest.raises(ValidationError):
        module.add_device("device_1", VALID_RAW)
    with pytest.raises(ValidationError):
        module.add_device("device_2", {**VALID_RAW, "entity_id": "sensor.nope"})

    updated = module.update_device("device_1", {"priority": 10, "name": "Device 2"})
    assert updated.config.priority == 10
    assert updated.name == "Device 2"
    assert updated.config.entity_id == "switch.device_1"
    with pytest.raises(KeyError):
        module.update_device("missing", {"priority": 10})
    with pytest.raises(ValidationError):
        module.update_device("device_1", {"key": "other"})
    with pytest.raises(ValidationError):
        module.update_device("device_1", {"priority": 0})

    assert module.list_devices() == [{"key": "device_1", **serialize_device(updated)}]
    assert module.plan_metadata() == {
        "device_1": {
            "name": "Device 2",
            "priority": 10,
            "flexibility": "preemptible",
            "power_w": 1200.0,
        }
    }
    assert module.get_settings("device_1") == updated
    assert module.get_settings("missing") is None

    module.set_override("device_1", "on")
    assert module.get_state("device_1").override is Override.ON
    with pytest.raises(KeyError):
        module.set_override("missing", "on")
    with pytest.raises(ValidationError):
        module.set_override("device_1", "bogus")

    module.remove_device("device_1")
    assert module.device_keys() == []
    assert module.get_state("device_1") is None
    assert storage.config["modules"]["devices"]["devices"] == {}
    assert storage.state["devices"] == {}
    with pytest.raises(KeyError):
        module.remove_device("device_1")


def test_parse_devices_section_duplicate_entity_and_limit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        result, dropped = parse_devices_section_with_invalid(
            {
                "devices": {
                    "first": {**VALID_RAW, "entity_id": "switch.device_1"},
                    "second": {**VALID_RAW, "entity_id": "switch.device_1"},
                }
            }
        )
    assert list(result) == ["first"]
    assert dropped == ["second"]
    assert "duplicate entity_id for key second" in caplog.text

    raw_devices = {
        f"device_{index}": {
            **VALID_RAW,
            "entity_id": f"switch.device_{index}",
            "name": f"Device {index}",
        }
        for index in range(1, MAX_DEVICES + 2)
    }
    with caplog.at_level(logging.WARNING):
        loaded, dropped = parse_devices_section_with_invalid({"devices": raw_devices})
    assert len(loaded) == MAX_DEVICES
    assert dropped == [f"device_{MAX_DEVICES + 1}"]
    assert "above the limit" in caplog.text


async def test_add_and_update_reject_duplicate_entity_and_limit(
    hass: HomeAssistant,
) -> None:
    devices = {
        f"device_{index}": {
            **VALID_RAW,
            "entity_id": f"switch.device_{index}",
            "name": f"Device {index}",
        }
        for index in range(1, MAX_DEVICES + 1)
    }
    module, _ = await _make_module(hass, devices)
    assert len(module.device_keys()) == MAX_DEVICES
    with pytest.raises(ValidationError):
        module.add_device(
            "device_extra",
            {**VALID_RAW, "entity_id": "switch.device_extra"},
        )

    small, _ = await _make_module(hass, {"one": {**VALID_RAW, "entity_id": "switch.device_1"}})
    with pytest.raises(ValidationError):
        small.add_device("two", {**VALID_RAW, "entity_id": "switch.device_1"})
    small.add_device("two", {**VALID_RAW, "entity_id": "switch.device_2"})
    with pytest.raises(ValidationError):
        small.update_device("two", {"entity_id": "switch.device_1"})


async def test_unknown_pilot_state_preserves_state_and_skips_runtime_or_grace(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set("switch.device_1", "on")
    raw = {**VALID_RAW, "manual_grace_s": 300}
    module, _ = await _make_module(hass, {"device_1": raw})
    module.prepare(NOW)
    module.prepare(NOW + timedelta(hours=1))
    before = module.get_state("device_1")
    assert before is not None and before.is_on is True
    assert before.manual_grace_until is None
    assert before.runtime_24h_s == pytest.approx(3600.0, abs=1.0)

    hass.states.async_set("switch.device_1", "unavailable")
    module.prepare(NOW + timedelta(hours=1, seconds=100))
    assert module.get_state("device_1") == before

    hass.states.async_set("switch.device_1", "unknown")
    module.prepare(NOW + timedelta(hours=1, seconds=200))
    assert module.get_state("device_1") == before

    hass.states.async_remove("switch.device_1")
    module.prepare(NOW + timedelta(hours=1, seconds=300))
    assert module.get_state("device_1") == before

    hass.states.async_set("switch.device_1", "on")
    module.prepare(NOW + timedelta(hours=1, seconds=310))
    after = module.get_state("device_1")
    assert after is not None
    assert after.manual_grace_until is None
    assert 3600.0 <= after.runtime_24h_s <= 3920.0


async def test_unknown_pilot_state_blocks_commands_and_preserves_restart_state(
    hass: HomeAssistant,
) -> None:
    calls: list[str] = []

    def record(call: Any) -> None:
        calls.append(str(call.service))

    hass.services.async_register("homeassistant", "turn_on", record)
    hass.services.async_register("homeassistant", "turn_off", record)
    hass.states.async_set("switch.device_1", "on")
    module, _ = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(NOW)
    before = module.get_state("device_1")
    assert before is not None and before.is_on is True
    hass.states.async_set("switch.device_1", "unavailable")
    module.prepare(NOW + timedelta(seconds=10))
    module.apply(
        [Grant("device_1", False, Reason.SENSORS_UNAVAILABLE)], NOW + timedelta(seconds=10)
    )
    await hass.async_block_till_done()
    assert calls == []
    assert module.get_state("device_1") == before

    persisted = serialize_device_state(
        DeviceState(is_on=True, runtime_24h_s=120.0, runtime_segments=(RuntimeSegment(NOW),))
    )
    module2, _ = await _make_module(
        hass,
        {"device_1": VALID_RAW},
        {"device_1": persisted},
    )
    hass.states.async_remove("switch.device_1")
    module2.prepare(NOW)
    assert module2.get_state("device_1") == parse_device_state(persisted)
    hass.states.async_set("switch.device_1", "on")
    module2.prepare(NOW + timedelta(seconds=10))
    state = module2.get_state("device_1")
    assert state is not None and state.manual_grace_until is None


async def test_state_written_periodically_when_changed_and_on_stop(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    freezer.move_to(start)
    hass.states.async_set("switch.device_1", "off")
    storage = HousemindStorage(hass)
    await storage.async_load()
    storage.config = {
        "energy": {},
        "modules": {"devices": {"devices": {"device_1": VALID_RAW}}},
    }
    storage.state = {"devices": {}}
    module = DevicesModule()
    module.bind_storage(storage)
    await module.async_setup(hass)

    def fire_interval() -> None:
        async_fire_time_changed(
            hass, dt_util.utcnow() + timedelta(seconds=STATE_SAVE_INTERVAL_S + 1)
        )

    fire_interval()
    await hass.async_block_till_done()
    assert "housemind_state" in hass_storage
    assert hass_storage["housemind_state"]["data"]["devices"]["device_1"]["override"] == "auto"
    assert module._state_dirty is False

    writes = AsyncMock(wraps=storage.async_flush_state)
    monkeypatch.setattr(storage, "async_flush_state", writes)
    fire_interval()
    await hass.async_block_till_done()
    assert writes.await_count == 0

    hass.states.async_set("switch.device_1", "on")
    module.prepare(dt_util.utcnow())
    assert module._state_dirty is True
    fire_interval()
    await hass.async_block_till_done()
    assert writes.await_count == 1
    persisted = hass_storage["housemind_state"]["data"]["devices"]["device_1"]
    assert persisted["segments"]

    hass.states.async_set("switch.device_1", "off")
    module.prepare(dt_util.utcnow() + timedelta(seconds=10))
    assert module._state_dirty is True
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert writes.await_count == 2
    await module.async_unload()


async def test_force_override_expires_after_24h_and_restarts(
    hass: HomeAssistant,
    freezer: Any,
) -> None:
    start = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    freezer.move_to(start)
    hass.states.async_set("switch.device_1", "off")
    module, storage = await _make_module(hass, {"device_1": VALID_RAW})
    module.prepare(start)
    module.set_override("device_1", "on")
    expected_until = start + timedelta(seconds=FORCE_MAX_S)
    assert module.get_state("device_1").override is Override.ON
    assert module._override_until["device_1"] == expected_until
    serialized = storage.state["devices"]["device_1"]
    assert serialized["override_until"] == expected_until.isoformat()

    later = start + timedelta(hours=2)
    freezer.move_to(later)
    module.set_override("device_1", "off")
    assert module._override_until["device_1"] == later + timedelta(seconds=FORCE_MAX_S)
    module.set_override("device_1", "off")
    assert module._override_until["device_1"] == later + timedelta(seconds=FORCE_MAX_S)

    expiry = later + timedelta(seconds=FORCE_MAX_S)
    freezer.move_to(expiry - timedelta(seconds=1))
    module.prepare(expiry - timedelta(seconds=1))
    assert module.get_state("device_1").override is Override.OFF
    freezer.move_to(expiry)
    module.prepare(expiry)
    assert module.get_state("device_1").override is Override.AUTO
    assert module._override_until["device_1"] is None
    assert storage.state["devices"]["device_1"]["override"] == "auto"
    assert storage.state["devices"]["device_1"]["override_until"] is None

    # New selection restarts the delay from the new instant.
    restart = expiry + timedelta(minutes=5)
    freezer.move_to(restart)
    module.set_override("device_1", "on")
    assert module._override_until["device_1"] == restart + timedelta(seconds=FORCE_MAX_S)
    await module.async_unload()


async def test_persisted_override_until_restored_and_legacy_expires(
    hass: HomeAssistant,
    freezer: Any,
) -> None:
    start = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    freezer.move_to(start)
    hass.states.async_set("switch.device_1", "off")
    until = start + timedelta(hours=10)
    persisted = serialize_device_state(DeviceState(is_on=False, override=Override.ON), until)
    module, _ = await _make_module(hass, {"device_1": VALID_RAW}, {"device_1": persisted})
    assert module.get_state("device_1").override is Override.ON
    assert module._override_until["device_1"] == until
    module.prepare(until - timedelta(seconds=1))
    assert module.get_state("device_1").override is Override.ON
    module.prepare(until)
    assert module.get_state("device_1").override is Override.AUTO
    await module.async_unload()

    legacy = serialize_device_state(DeviceState(is_on=False, override=Override.ON))
    legacy.pop("override_until")
    module2, _ = await _make_module(hass, {"device_1": VALID_RAW}, {"device_1": legacy})
    assert module2.get_state("device_1").override is Override.AUTO
    assert module2._override_until["device_1"] is None
    await module2.async_unload()


async def test_measured_power_uses_last_reported_when_stable(
    hass: HomeAssistant,
    freezer: Any,
) -> None:
    start = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    freezer.move_to(start)
    hass.states.async_set("switch.device_1", "on")
    hass.states.async_set("sensor.device_1_power", "500")
    report_time = start + timedelta(seconds=90)
    freezer.move_to(report_time)
    hass.states.async_set("sensor.device_1_power", "500")
    reported_state = hass.states.get("sensor.device_1_power")
    assert reported_state is not None
    assert reported_state.last_updated == start
    assert reported_state.last_reported == report_time
    raw = {**VALID_RAW, "measured_power_entity": "sensor.device_1_power"}
    module, _ = await _make_module(hass, {"device_1": raw})
    module.prepare(report_time)
    state = module.get_state("device_1")
    assert state is not None and state.measured_power_w == 500.0
    await module.async_unload()


async def test_stop_listener_handle_is_cleared_before_unload(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    hass.states.async_set("switch.device_1", "off")
    module, _ = await _make_module(hass, {"device_1": VALID_RAW})
    assert module._cancel_stop_listener is not None
    with caplog.at_level(logging.ERROR):
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert module._cancel_stop_listener is None
        await module.async_unload()
    assert "Unable to remove unknown job listener" not in caplog.text
