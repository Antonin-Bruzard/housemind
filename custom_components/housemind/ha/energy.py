"""Energy configuration, sensor reading and, off-peak detection (A14, S3)."""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State

from ..core.budget import EnergyConfig, EnergyMode, EnergyReadings
from ..core.validation import (
    MAX_DURATION_S,
    MAX_POWER_W,
    ValidationError,
    validate_age,
    validate_bool,
    validate_number,
)

_LOGGER = logging.getLogger(__name__)
_CONVERSION_ERRORS = (TypeError, ValueError)

ENTITY_ID_PATTERN = re.compile(r"^([a-z][a-z0-9_]*)\.([a-z0-9_]+)$")
POWER_ENTITY_DOMAINS = frozenset({"sensor"})
OFFPEAK_ENTITY_DOMAINS = frozenset({"binary_sensor", "input_boolean", "schedule"})
ENERGY_ENTITY_FIELDS: tuple[str, ...] = (
    "solar_power",
    "load_power",
    "grid_power",
    "battery_power",
    "battery_soc",
    "offpeak_entity",
)

MODE_VALUES = frozenset({"estimated", "grid"})
MAX_NAME_LENGTH = 255


def is_valid_entity_id(value: object, domains: frozenset[str]) -> bool:
    """Tell whether a value is an entity id in one of the allowed domains."""
    if not isinstance(value, str) or len(value) > MAX_NAME_LENGTH:
        return False
    match = ENTITY_ID_PATTERN.fullmatch(value)
    return match is not None and match.group(1) in domains


@dataclass(frozen=True, slots=True)
class EnergySettings:
    """Energy section of the ``housemind`` configuration store."""

    solar_power: str | None = None
    load_power: str | None = None
    grid_power: str | None = None
    battery_power: str | None = None
    battery_soc: str | None = None
    offpeak_entity: str | None = None
    config: EnergyConfig = field(default_factory=EnergyConfig)

    @classmethod
    def from_dict(cls, raw: object) -> EnergySettings:
        """Load the energy section element by element (S4)."""
        defaults = EnergySettings()
        if not isinstance(raw, dict):
            return defaults

        def entity(field_name: str, domains: frozenset[str]) -> str | None:
            if field_name not in raw or raw[field_name] is None:
                return None
            value = raw[field_name]
            if not is_valid_entity_id(value, domains):
                _LOGGER.warning("Ignoring invalid energy setting %s", field_name)
                return None
            return str(value)

        def number(
            field_name: str,
            default: float,
            *,
            minimum: float,
            maximum: float,
        ) -> float:
            if field_name not in raw:
                return default
            try:
                return validate_number(
                    raw[field_name], minimum=minimum, maximum=maximum, name=field_name
                )
            except ValidationError:
                _LOGGER.warning("Ignoring invalid energy setting %s", field_name)
                return default

        def boolean(field_name: str, default: bool) -> bool:
            if field_name not in raw:
                return default
            try:
                return validate_bool(raw[field_name], name=field_name)
            except ValidationError:
                _LOGGER.warning("Ignoring invalid energy setting %s", field_name)
                return default

        def mode_value() -> str:
            if "mode" not in raw:
                return defaults.config.mode.value
            value = raw["mode"]
            if not isinstance(value, str) or value not in MODE_VALUES:
                _LOGGER.warning("Ignoring invalid energy setting %s", "mode")
                return defaults.config.mode.value
            return value

        grid_max_raw = raw.get("grid_max_w")
        grid_max_w: float | None = None
        if grid_max_raw is not None:
            try:
                grid_max_w = validate_number(
                    grid_max_raw,
                    minimum=0.0,
                    maximum=MAX_POWER_W,
                    name="grid_max_w",
                )
            except ValidationError:
                _LOGGER.warning("Ignoring invalid energy setting %s", "grid_max_w")

        base = defaults.config
        config = EnergyConfig(
            mode=EnergyMode(mode_value()),
            margin_w=number("margin_w", base.margin_w, minimum=0.0, maximum=MAX_POWER_W),
            soc_min=number("soc_min", base.soc_min, minimum=0.0, maximum=100.0),
            allow_discharge=boolean("allow_discharge", base.allow_discharge),
            battery_use_cap=boolean("battery_use_cap", base.battery_use_cap),
            discharge_cap_w=number(
                "discharge_cap_w",
                base.discharge_cap_w,
                minimum=0.0,
                maximum=MAX_POWER_W,
            ),
            charge_deadband_w=number(
                "charge_deadband_w",
                base.charge_deadband_w,
                minimum=0.0,
                maximum=MAX_POWER_W,
            ),
            grid_max_w=grid_max_w,
            fail_safe=boolean("fail_safe", base.fail_safe),
            max_age_s=number(
                "max_age_s",
                base.max_age_s,
                minimum=0.0,
                maximum=MAX_DURATION_S,
            ),
        )
        return cls(
            solar_power=entity("solar_power", POWER_ENTITY_DOMAINS),
            load_power=entity("load_power", POWER_ENTITY_DOMAINS),
            grid_power=entity("grid_power", POWER_ENTITY_DOMAINS),
            battery_power=entity("battery_power", POWER_ENTITY_DOMAINS),
            battery_soc=entity("battery_soc", POWER_ENTITY_DOMAINS),
            offpeak_entity=entity("offpeak_entity", OFFPEAK_ENTITY_DOMAINS),
            config=config,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the energy section in its canonical shape."""
        config = self.config
        return {
            "solar_power": self.solar_power,
            "load_power": self.load_power,
            "grid_power": self.grid_power,
            "battery_power": self.battery_power,
            "battery_soc": self.battery_soc,
            "offpeak_entity": self.offpeak_entity,
            "mode": config.mode.value,
            "margin_w": config.margin_w,
            "soc_min": config.soc_min,
            "allow_discharge": config.allow_discharge,
            "battery_use_cap": config.battery_use_cap,
            "discharge_cap_w": config.discharge_cap_w,
            "charge_deadband_w": config.charge_deadband_w,
            "grid_max_w": config.grid_max_w,
            "fail_safe": config.fail_safe,
            "max_age_s": config.max_age_s,
        }


@dataclass(frozen=True, slots=True)
class EnergySnapshot:
    """Validated readings plus the safe plan view of the sources."""

    readings: EnergyReadings
    sources: dict[str, float | None]
    unavailable_sources: list[str]


def offpeak_active(hass: HomeAssistant, settings: EnergySettings) -> bool:
    """Tell whether the configured off-peak entity is currently on."""
    entity_id = settings.offpeak_entity
    if entity_id is None:
        return False
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return False
    return state.state == STATE_ON


def _reading_timestamp(state: State) -> datetime | None:
    timestamps = [
        timestamp
        for timestamp in (state.last_updated, state.last_reported)
        if isinstance(timestamp, datetime)
    ]
    return max(timestamps) if timestamps else None


def _read_raw(hass: HomeAssistant, entity_id: str | None) -> tuple[float | None, datetime | None]:
    if entity_id is None:
        return None, None
    state = hass.states.get(entity_id)
    if state is None:
        return None, None
    timestamp = _reading_timestamp(state)
    if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None, timestamp
    try:
        value = float(state.state)
    except _CONVERSION_ERRORS:
        return None, timestamp
    return value, timestamp


def _safe_value(
    value: float | None,
    timestamp: datetime | None,
    now: datetime,
    *,
    minimum: float,
    maximum: float,
    max_age_s: float,
) -> float | None:
    if value is None or timestamp is None:
        return None
    try:
        number = validate_number(value, minimum=minimum, maximum=maximum, name="reading")
        validate_age(timestamp, now, max_age_s=max_age_s, name="reading_at")
    except ValidationError:
        return None
    if not math.isfinite(number):
        return None
    return round(number, 1)


def read_energy_snapshot(
    hass: HomeAssistant, settings: EnergySettings, now: datetime
) -> EnergySnapshot:
    """Read every energy entity and build readings with per-reading timestamps."""
    solar_w, solar_at = _read_raw(hass, settings.solar_power)
    load_w, load_at = _read_raw(hass, settings.load_power)
    grid_w, grid_at = _read_raw(hass, settings.grid_power)
    battery_w, battery_at = _read_raw(hass, settings.battery_power)
    battery_soc, battery_soc_at = _read_raw(hass, settings.battery_soc)
    readings = EnergyReadings(
        solar_w=solar_w,
        load_w=load_w,
        grid_w=grid_w,
        battery_w=battery_w,
        battery_soc=battery_soc,
        solar_at=solar_at,
        load_at=load_at,
        grid_at=grid_at,
        battery_w_at=battery_at,
        battery_soc_at=battery_soc_at,
    )
    max_age_s = settings.config.max_age_s
    sources: dict[str, float | None] = {
        "solar_w": _safe_value(
            solar_w,
            solar_at,
            now,
            minimum=0.0,
            maximum=MAX_POWER_W,
            max_age_s=max_age_s,
        ),
        "load_w": _safe_value(
            load_w,
            load_at,
            now,
            minimum=0.0,
            maximum=MAX_POWER_W,
            max_age_s=max_age_s,
        ),
        "grid_w": _safe_value(
            grid_w,
            grid_at,
            now,
            minimum=-MAX_POWER_W,
            maximum=MAX_POWER_W,
            max_age_s=max_age_s,
        ),
        "battery_w": _safe_value(
            battery_w,
            battery_at,
            now,
            minimum=-MAX_POWER_W,
            maximum=MAX_POWER_W,
            max_age_s=max_age_s,
        ),
        "battery_soc": _safe_value(
            battery_soc,
            battery_soc_at,
            now,
            minimum=0.0,
            maximum=100.0,
            max_age_s=max_age_s,
        ),
    }
    unavailable: list[str] = []
    if settings.solar_power is not None and sources["solar_w"] is None:
        unavailable.append("solar")
    if settings.load_power is not None and sources["load_w"] is None:
        unavailable.append("load")
    if settings.grid_power is not None and sources["grid_w"] is None:
        unavailable.append("grid")
    if (
        (settings.battery_power is not None or settings.battery_soc is not None)
        and sources["battery_w"] is None
        and sources["battery_soc"] is None
    ):
        unavailable.append("battery")
    return EnergySnapshot(
        readings=readings,
        sources=sources,
        unavailable_sources=unavailable,
    )


__all__ = [
    "ENERGY_ENTITY_FIELDS",
    "EnergySettings",
    "EnergySnapshot",
    "OFFPEAK_ENTITY_DOMAINS",
    "POWER_ENTITY_DOMAINS",
    "is_valid_entity_id",
    "offpeak_active",
    "read_energy_snapshot",
]
