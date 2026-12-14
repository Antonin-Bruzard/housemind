"""Replay parity scenarios through House Mind core and devices logic."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from custom_components.housemind.core.allocator import Arbiter
from custom_components.housemind.core.budget import (
    EnergyConfig,
    EnergyMode,
    EnergyReadings,
    compute_budget,
)
from custom_components.housemind.core.contract import Demand, Flexibility, Grant
from custom_components.housemind.modules.devices.logic import (
    MODULE_ID,
    Action,
    DeviceConfig,
    DeviceState,
    Override,
    RuntimeBucket,
    RuntimeSegment,
    build_demand,
    decide_action,
    detect_manual_action,
    update_runtime,
)

SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"
EXPECTED_DIR = Path(__file__).resolve().parent / "expected"

SUPPORTED_SETTINGS = frozenset(
    {
        "margin_w",
        "hysteresis_w",
        "soc_min",
        "allow_discharge",
        "discharge_cap_w",
        "battery_use_cap",
        "mode",
        "grid_max_w",
        "fail_safe",
        "max_age_s",
        "hc_boost",
        "hc_ignore_min_times",
        "settle_s",
        "manual_grace_s",
        "battery_charge_positive",
        "charge_deadband_w",
        "battery_no_budget_when_charging",
    }
)
FIXED_SETTINGS: dict[str, object] = {
    "settle_s": 30.0,
    "hc_boost": True,
    "hc_ignore_min_times": True,
    "battery_charge_positive": True,
    "battery_no_budget_when_charging": True,
    "charge_deadband_w": 50.0,
}


def _validate_settings(settings: dict[str, Any]) -> None:
    unknown = set(settings) - SUPPORTED_SETTINGS
    if unknown:
        raise ValueError(f"unsupported scenario settings: {sorted(unknown)}")
    for key, expected in FIXED_SETTINGS.items():
        if key not in settings:
            continue
        value = settings[key]
        if isinstance(expected, bool):
            matches = value is expected
        else:
            matches = float(value) == float(expected)
        if not matches:
            raise ValueError(f"unsupported setting {key}={value!r}; only {expected!r} is supported")
    if settings.get("mode", "estimated") not in {"estimated", "grid"}:
        raise ValueError(f"unsupported mode {settings['mode']!r}")


class DeviceModule:
    """Minimal consumer module declaring precomputed device demands."""

    module_id = MODULE_ID
    interval_s = 10.0

    def __init__(self, demands: list[Demand]) -> None:
        self._demands = demands
        self.grants: dict[str, Grant] = {}

    async def async_setup(self, host: object) -> None:
        return None

    async def async_unload(self) -> None:
        return None

    def declare(self, now: datetime) -> list[Demand]:
        return list(self._demands)

    def apply(self, grants: list[Grant], now: datetime) -> None:
        self.grants = {grant.key: grant for grant in grants}


def _parse_at(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment


def _override(value: str) -> Override:
    return {
        "auto": Override.AUTO,
        "on": Override.ON,
        "off": Override.OFF,
    }[value]


def _bucketize(start: datetime, end: datetime) -> list[RuntimeBucket]:
    buckets: list[RuntimeBucket] = []
    cursor = start.replace(second=0, microsecond=0)
    while cursor < end:
        minute_end = cursor + timedelta(minutes=1)
        overlap_start = max(start, cursor)
        overlap_end = min(end, minute_end)
        added = (overlap_end - overlap_start).total_seconds()
        if added > 0:
            buckets.append(RuntimeBucket(cursor, min(60.0, added)))
        cursor = minute_end
    return buckets


def _device_config(device: dict[str, Any], settings: dict[str, Any]) -> DeviceConfig:
    return DeviceConfig(
        key=device["key"],
        entity_id=device["entity_id"],
        power_w=float(device["power_w"]),
        priority=int(device.get("priority", 10)),
        min_on_s=int(device.get("min_on_s", 60)),
        min_off_s=int(device.get("min_off_s", 60)),
        hysteresis_w=float(settings.get("hysteresis_w", device.get("hysteresis_w", 0.0))),
        base_flexibility=Flexibility(device.get("base_flexibility", "preemptible")),
        hc_fallback=bool(device.get("hc_fallback", True)),
        min_runtime_24h_s=int(device.get("min_runtime_24h_s", 0)),
        manual_grace_s=int(settings.get("manual_grace_s", device.get("manual_grace_s", 900))),
    )


def _initial_state(
    device: dict[str, Any],
    at: datetime,
    override: Override,
) -> DeviceState:
    initial = device.get("initial", {})
    is_on = bool(initial.get("is_on", False))
    since_s = float(initial.get("since_s", 0.0))
    past_runtime_s = float(initial.get("past_runtime_s", 0.0))
    last_change = at - timedelta(seconds=since_s)
    buckets: list[RuntimeBucket] = []
    if past_runtime_s > 0:
        end = last_change - timedelta(seconds=60)
        start = end - timedelta(seconds=past_runtime_s)
        buckets = _bucketize(start, end)
    segments: tuple[RuntimeSegment, ...] = ()
    if is_on:
        segments = (RuntimeSegment(last_change, None),)
    return DeviceState(
        is_on=is_on,
        last_change_at=last_change,
        runtime_buckets=tuple(buckets),
        runtime_segments=segments,
        override=override,
    )


def _energy_config(settings: dict[str, Any]) -> EnergyConfig:
    return EnergyConfig(
        mode=EnergyMode.GRID
        if settings.get("mode", "estimated") == "grid"
        else EnergyMode.ESTIMATED,
        margin_w=float(settings.get("margin_w", 100.0)),
        soc_min=float(settings.get("soc_min", 20.0)),
        allow_discharge=bool(settings.get("allow_discharge", True)),
        battery_use_cap=bool(settings.get("battery_use_cap", False)),
        discharge_cap_w=float(settings.get("discharge_cap_w", 5000.0)),
        charge_deadband_w=float(settings.get("charge_deadband_w", 50.0)),
        grid_max_w=(None if settings.get("grid_max_w") is None else float(settings["grid_max_w"])),
        fail_safe=bool(settings.get("fail_safe", True)),
        max_age_s=float(settings.get("max_age_s", 30.0)),
    )


def _reading(
    inputs: dict[str, Any],
    name: str,
    now: datetime,
) -> tuple[float | None, datetime | None]:
    value = inputs.get(name)
    if value is None:
        return None, None
    age_s = float(inputs.get(f"{name}_age_s", 0.0))
    return float(value), now - timedelta(seconds=age_s)


def _readings(inputs: dict[str, Any], now: datetime) -> EnergyReadings:
    solar_w, solar_at = _reading(inputs, "solar_w", now)
    load_w, load_at = _reading(inputs, "load_w", now)
    grid_w, grid_at = _reading(inputs, "grid_w", now)
    soc, soc_at = _reading(inputs, "battery_soc", now)
    battery_w, battery_at = _reading(inputs, "battery_w", now)
    return EnergyReadings(
        solar_w=solar_w,
        load_w=load_w,
        grid_w=grid_w,
        battery_soc=soc,
        battery_w=battery_w,
        solar_at=solar_at,
        load_at=load_at,
        grid_at=grid_at,
        battery_soc_at=soc_at,
        battery_w_at=battery_at,
    )


def replay(scenario: dict[str, Any]) -> list[dict[str, bool]]:
    """Run one scenario through the House Mind arbiter and devices logic."""
    settings = scenario.get("settings", {})
    _validate_settings(settings)
    devices = scenario["devices"]
    configs = {device["key"]: _device_config(device, settings) for device in devices}
    first_at = _parse_at(scenario["steps"][0]["at"])
    states: dict[str, DeviceState] = {
        device["key"]: _initial_state(device, first_at, Override.AUTO) for device in devices
    }
    pending: dict[str, bool] = {}
    arbiter = Arbiter()
    energy_config = _energy_config(settings)
    output: list[dict[str, bool]] = []

    for step in scenario["steps"]:
        now = _parse_at(step["at"])
        observed: dict[str, bool] = {}
        for key in configs:
            observed[key] = pending.get(key, states[key].is_on)
        pending.clear()
        for key, value in (step.get("observed") or {}).items():
            observed[key] = bool(value)
        for key, value in (step.get("overrides") or {}).items():
            states[key] = replace(states[key], override=_override(value))

        for key, config in configs.items():
            state = states[key]
            state = detect_manual_action(config, state, observed[key], now)
            state = update_runtime(state, observed[key], now)
            states[key] = state

        if step.get("restart"):
            arbiter = Arbiter()

        hc_active = bool(step.get("hc_active", False))
        demands = [build_demand(configs[key], states[key], hc_active, now) for key in configs]
        module = DeviceModule(demands)
        active_power = sum(config.power_w for key, config in configs.items() if states[key].is_on)
        budget = compute_budget(
            energy_config,
            _readings(step.get("inputs") or {}, now),
            active_power,
            now,
        )
        grants = {grant.key: grant for grant in arbiter.run_cycle([module], now, budget)[MODULE_ID]}

        result: dict[str, bool] = {}
        for key, config in configs.items():
            state = states[key]
            action = decide_action(config, state, grants[key], now)
            if action is Action.TURN_ON:
                target = True
            elif action is Action.TURN_OFF:
                target = False
            else:
                target = state.is_on
            if action is not Action.NONE:
                state = replace(
                    state,
                    last_command_at=now,
                    last_commanded_on=target,
                )
                pending[key] = target
            states[key] = state
            result[key] = target
        output.append(result)
    return output


def load_scenario(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
