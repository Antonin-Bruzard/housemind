"""Demand building tests for the devices module (A7, A21)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.contract import Flexibility
from custom_components.housemind.core.validation import ValidationError
from custom_components.housemind.modules.devices.logic import (
    MODULE_ID,
    DeviceConfig,
    DeviceState,
    Override,
    RuntimeSegment,
    build_demand,
    deficit_s,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def on_state(**overrides: object) -> DeviceState:
    values: dict[str, object] = {
        "is_on": True,
        "last_change_at": NOW - timedelta(minutes=5),
        "runtime_segments": (RuntimeSegment(NOW - timedelta(minutes=5), None),),
    }
    values.update(overrides)
    return DeviceState(**values)  # type: ignore[arg-type]


def make_config(**overrides: object) -> DeviceConfig:
    values: dict[str, object] = {
        "key": "water_heater",
        "entity_id": "switch.fake_device",
        "power_w": 2000.0,
        "priority": 5,
        "min_on_s": 120,
        "min_off_s": 300,
        "hysteresis_w": 150.0,
        "min_runtime_24h_s": 7200,
        "manual_grace_s": 900,
    }
    values.update(overrides)
    return DeviceConfig(**values)  # type: ignore[arg-type]


def test_build_demand_maps_config_and_state() -> None:
    demand = build_demand(make_config(), DeviceState(is_on=False), False, NOW)
    assert demand.key == "water_heater"
    assert demand.module == MODULE_ID
    assert demand.priority == 5
    assert demand.power_w == 2000.0
    assert demand.wants_power is True
    assert demand.active is False
    assert demand.flexibility is Flexibility.PREEMPTIBLE
    assert demand.min_on_s == 120
    assert demand.min_off_s == 300
    assert demand.hysteresis_w == 150.0
    assert demand.declared_at == NOW


def test_measured_power_is_used_only_when_on() -> None:
    config = make_config()
    on = build_demand(config, on_state(measured_power_w=1750.0), False, NOW)
    assert on.power_w == 1750.0
    assert on.active is True
    off = build_demand(config, DeviceState(is_on=False, measured_power_w=12.0), False, NOW)
    assert off.power_w == 2000.0
    assert off.active is False


def test_base_flexibility_is_preserved() -> None:
    demand = build_demand(
        make_config(base_flexibility=Flexibility.PROTECTED),
        on_state(),
        False,
        NOW,
    )
    assert demand.flexibility is Flexibility.PROTECTED


def test_offpeak_forces_device_below_quota() -> None:
    demand = build_demand(make_config(), DeviceState(is_on=False), True, NOW)
    assert demand.flexibility is Flexibility.FORCED
    assert demand.wants_power is True


def test_offpeak_ignored_when_hc_fallback_disabled() -> None:
    demand = build_demand(make_config(hc_fallback=False), DeviceState(is_on=False), True, NOW)
    assert demand.flexibility is Flexibility.PREEMPTIBLE


def test_quota_reached_stops_offpeak_force_but_keeps_surplus_demand() -> None:
    state = DeviceState(is_on=False, runtime_24h_s=7200.0)
    demand = build_demand(make_config(), state, True, NOW)
    assert demand.flexibility is Flexibility.PREEMPTIBLE
    assert demand.wants_power is True


def test_quota_reached_never_caps_surplus_demand() -> None:
    state = on_state(runtime_24h_s=7200.0)
    demand = build_demand(make_config(), state, False, NOW)
    assert demand.flexibility is Flexibility.PREEMPTIBLE
    assert demand.wants_power is True
    assert demand.active is True


def test_offpeak_inactive_is_preemptible_below_quota() -> None:
    state = on_state(runtime_24h_s=7199.9)
    demand = build_demand(make_config(), state, False, NOW)
    assert demand.flexibility is Flexibility.PREEMPTIBLE
    assert demand.wants_power is True


def test_quota_zero_is_disabled() -> None:
    state = on_state(runtime_24h_s=86_400.0)
    demand = build_demand(make_config(min_runtime_24h_s=0), state, True, NOW)
    assert demand.flexibility is Flexibility.PREEMPTIBLE
    assert demand.wants_power is True


def test_deficit_s_reports_remaining_minimum_runtime() -> None:
    config = make_config()
    assert deficit_s(config, DeviceState(runtime_24h_s=0.0)) == 7200.0
    assert deficit_s(config, DeviceState(runtime_24h_s=3600.0)) == 3600.0
    assert deficit_s(config, DeviceState(runtime_24h_s=7199.5)) == 0.5
    assert deficit_s(config, DeviceState(runtime_24h_s=7200.0)) == 0.0
    assert deficit_s(config, DeviceState(runtime_24h_s=9000.0)) == 0.0


def test_deficit_s_is_zero_when_quota_disabled() -> None:
    config = make_config(min_runtime_24h_s=0)
    assert deficit_s(config, DeviceState(runtime_24h_s=0.0)) == 0.0


def test_deficit_s_validates_arguments() -> None:
    config = make_config()
    state = DeviceState()
    with pytest.raises(ValidationError):
        deficit_s("config", state)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        deficit_s(config, "state")  # type: ignore[arg-type]


def test_manual_override_on_forces_power_even_at_quota() -> None:
    state = DeviceState(is_on=False, runtime_24h_s=7200.0, override=Override.ON)
    demand = build_demand(make_config(), state, False, NOW)
    assert demand.flexibility is Flexibility.FORCED
    assert demand.wants_power is True


def test_manual_override_off_beats_offpeak_force() -> None:
    state = DeviceState(is_on=False, override=Override.OFF)
    demand = build_demand(make_config(), state, True, NOW)
    assert demand.flexibility is Flexibility.FORCED
    assert demand.wants_power is False


def test_manual_override_off_forces_no_power() -> None:
    state = on_state(override=Override.OFF)
    demand = build_demand(make_config(), state, True, NOW)
    assert demand.flexibility is Flexibility.FORCED
    assert demand.wants_power is False


def test_manual_override_beats_grace() -> None:
    state = DeviceState(
        is_on=False,
        manual_grace_until=NOW + timedelta(seconds=600),
        override=Override.ON,
    )
    demand = build_demand(make_config(), state, False, NOW)
    assert demand.flexibility is Flexibility.FORCED
    assert demand.wants_power is True


def test_grace_on_device_is_protected_and_wants_power() -> None:
    state = on_state(manual_grace_until=NOW + timedelta(seconds=600))
    demand = build_demand(make_config(), state, False, NOW)
    assert demand.flexibility is Flexibility.PROTECTED
    assert demand.wants_power is True


def test_grace_off_device_is_protected_and_wants_nothing() -> None:
    state = DeviceState(is_on=False, manual_grace_until=NOW + timedelta(seconds=600))
    demand = build_demand(make_config(), state, True, NOW)
    assert demand.flexibility is Flexibility.PROTECTED
    assert demand.wants_power is False


def test_grace_expires_at_its_end_instant() -> None:
    state = on_state(manual_grace_until=NOW)
    demand = build_demand(make_config(), state, False, NOW)
    assert demand.flexibility is Flexibility.PREEMPTIBLE


def test_build_demand_validates_arguments() -> None:
    config = make_config()
    state = DeviceState()
    with pytest.raises(ValidationError):
        build_demand("config", state, False, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        build_demand(config, "state", False, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        build_demand(config, state, "yes", NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        build_demand(config, state, False, datetime(2026, 1, 15, 12, 0))
