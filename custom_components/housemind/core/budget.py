"""Energy budget computation for the core arbiter (A14, A19, S3, S20)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .contract import Reason
from .validation import (
    MAX_DURATION_S,
    MAX_POWER_W,
    ValidationError,
    validate_age,
    validate_bool,
    validate_number,
    validate_timestamp,
)

MAX_TOTAL_POWER_W = 1_000_000.0


class EnergyMode(StrEnum):
    """Budget computation mode."""

    ESTIMATED = "estimated"
    GRID = "grid"


@dataclass(frozen=True, slots=True)
class EnergyConfig:
    """Configuration of the core energy budget."""

    mode: EnergyMode = EnergyMode.ESTIMATED
    margin_w: float = 100.0
    soc_min: float = 20.0
    allow_discharge: bool = True
    battery_use_cap: bool = False
    discharge_cap_w: float = 5000.0
    charge_deadband_w: float = 50.0
    grid_max_w: float | None = None
    fail_safe: bool = True
    max_age_s: float = 30.0


@dataclass(frozen=True, slots=True)
class EnergyReadings:
    """Sensor readings and their own timestamps (freshness is per reading)."""

    solar_w: float | None = None
    load_w: float | None = None
    grid_w: float | None = None
    battery_soc: float | None = None
    battery_w: float | None = None
    solar_at: datetime | None = None
    load_at: datetime | None = None
    grid_at: datetime | None = None
    battery_soc_at: datetime | None = None
    battery_w_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Budget:
    """Computed energy budget passed to the arbiter each cycle."""

    available_w: float
    base_load_w: float
    valid: bool
    reason: Reason
    grid_import_w: float = 0.0
    solar_w: float = 0.0
    battery_discharge_w: float = 0.0
    grid_max_w: float | None = None
    fail_safe: bool = True


def _validate_config(config: EnergyConfig) -> None:
    if not isinstance(config, EnergyConfig):
        raise ValidationError("config must be an EnergyConfig")
    if not isinstance(config.mode, EnergyMode):
        raise ValidationError("mode must be an EnergyMode value")
    validate_number(config.margin_w, minimum=0.0, maximum=MAX_POWER_W, name="margin_w")
    validate_number(config.soc_min, minimum=0.0, maximum=100.0, name="soc_min")
    validate_bool(config.allow_discharge, name="allow_discharge")
    validate_bool(config.battery_use_cap, name="battery_use_cap")
    validate_number(
        config.discharge_cap_w,
        minimum=0.0,
        maximum=MAX_POWER_W,
        name="discharge_cap_w",
    )
    validate_number(
        config.charge_deadband_w,
        minimum=0.0,
        maximum=MAX_POWER_W,
        name="charge_deadband_w",
    )
    if config.grid_max_w is not None:
        validate_number(config.grid_max_w, minimum=0.0, maximum=MAX_POWER_W, name="grid_max_w")
    validate_bool(config.fail_safe, name="fail_safe")
    validate_number(
        config.max_age_s,
        minimum=0.0,
        maximum=MAX_DURATION_S,
        name="max_age_s",
    )


def _required_reading(
    value: object,
    timestamp: object,
    now: datetime,
    *,
    name: str,
    minimum: float,
    maximum: float,
    max_age_s: float,
) -> float:
    if value is None:
        raise ValidationError(f"{name} is unavailable")
    if timestamp is None:
        raise ValidationError(f"{name} has no timestamp")
    number = validate_number(value, minimum=minimum, maximum=maximum, name=name)
    validate_age(timestamp, now, max_age_s=max_age_s, name=f"{name}_at")
    return number


def _optional_reading(
    value: object,
    timestamp: object,
    now: datetime,
    *,
    name: str,
    minimum: float,
    maximum: float,
    max_age_s: float,
) -> float | None:
    if value is None:
        return None
    try:
        return _required_reading(
            value,
            timestamp,
            now,
            name=name,
            minimum=minimum,
            maximum=maximum,
            max_age_s=max_age_s,
        )
    except ValidationError:
        return None


def _invalid_budget(config: EnergyConfig, base_load_w: float = 0.0) -> Budget:
    return Budget(
        available_w=0.0,
        base_load_w=base_load_w,
        valid=False,
        reason=Reason.SENSORS_UNAVAILABLE,
        grid_import_w=0.0,
        solar_w=0.0,
        battery_discharge_w=0.0,
        grid_max_w=config.grid_max_w,
        fail_safe=config.fail_safe,
    )


def compute_budget(
    config: EnergyConfig,
    readings: EnergyReadings,
    active_power_w: float,
    now: datetime,
) -> Budget:
    """Compute the available power budget from validated, fresh readings.

    Battery power convention: positive means charging, negative means
    discharging. In measured-grid mode the battery contribution is the
    remaining headroom under the discharge cap (the grid meter already sees
    the discharge currently in progress).
    """
    current = validate_timestamp(now, name="now")
    _validate_config(config)
    if not isinstance(readings, EnergyReadings):
        raise ValidationError("readings must be an EnergyReadings instance")
    active_power = validate_number(
        active_power_w,
        minimum=0.0,
        maximum=MAX_TOTAL_POWER_W,
        name="active_power_w",
    )

    solar_w: float | None = None
    load_w: float | None = None
    grid_w: float | None = None
    try:
        solar_w = _required_reading(
            readings.solar_w,
            readings.solar_at,
            current,
            name="solar_w",
            minimum=0.0,
            maximum=MAX_POWER_W,
            max_age_s=config.max_age_s,
        )
    except ValidationError:
        pass
    try:
        load_w = _required_reading(
            readings.load_w,
            readings.load_at,
            current,
            name="load_w",
            minimum=0.0,
            maximum=MAX_POWER_W,
            max_age_s=config.max_age_s,
        )
    except ValidationError:
        pass
    if config.mode is EnergyMode.GRID:
        try:
            grid_w = _required_reading(
                readings.grid_w,
                readings.grid_at,
                current,
                name="grid_w",
                minimum=-MAX_POWER_W,
                maximum=MAX_POWER_W,
                max_age_s=config.max_age_s,
            )
        except ValidationError:
            pass
    if solar_w is None or load_w is None or (config.mode is EnergyMode.GRID and grid_w is None):
        invalid_base_load_w = max(0.0, load_w - active_power) if load_w is not None else 0.0
        return _invalid_budget(config, base_load_w=invalid_base_load_w)

    battery_w = _optional_reading(
        readings.battery_w,
        readings.battery_w_at,
        current,
        name="battery_w",
        minimum=-MAX_POWER_W,
        maximum=MAX_POWER_W,
        max_age_s=config.max_age_s,
    )
    battery_soc = _optional_reading(
        readings.battery_soc,
        readings.battery_soc_at,
        current,
        name="battery_soc",
        minimum=0.0,
        maximum=100.0,
        max_age_s=config.max_age_s,
    )

    measured_discharge_w = 0.0
    battery_appoint_w = 0.0
    if (
        config.allow_discharge
        and battery_w is not None
        and battery_soc is not None
        and battery_soc >= config.soc_min
    ):
        signed_discharge_w = -battery_w
        if signed_discharge_w >= -config.charge_deadband_w:
            positive_discharge_w = max(0.0, signed_discharge_w)
            measured_discharge_w = min(config.discharge_cap_w, positive_discharge_w)
            if config.battery_use_cap:
                battery_appoint_w = max(0.0, config.discharge_cap_w - positive_discharge_w)

    base_load_w = max(0.0, load_w - active_power)

    if config.mode is EnergyMode.GRID:
        assert grid_w is not None
        available_w = -grid_w + active_power + battery_appoint_w - config.margin_w
        grid_import_w = grid_w
        battery_contribution_w = battery_appoint_w
    else:
        available_w = solar_w + measured_discharge_w - base_load_w - config.margin_w
        signed_charge_w = battery_w if battery_w is not None else 0.0
        grid_import_w = load_w - solar_w + signed_charge_w
        battery_contribution_w = measured_discharge_w

    return Budget(
        available_w=round(available_w, 1),
        base_load_w=round(base_load_w, 1),
        valid=True,
        reason=Reason.OK,
        grid_import_w=round(grid_import_w, 1),
        solar_w=round(solar_w, 1),
        battery_discharge_w=round(battery_contribution_w, 1),
        grid_max_w=config.grid_max_w,
        fail_safe=config.fail_safe,
    )
