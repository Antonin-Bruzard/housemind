"""Device configuration schema, parsing and serialization (A13, S2, S4, S5)."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ....core.contract import Flexibility
from ....core.validation import ValidationError
from ..logic import RUNTIME_WINDOW_S, DeviceConfig

_LOGGER = logging.getLogger(__name__)
_PARSE_ERRORS = (ValidationError, ValueError, TypeError)

CONTROLLABLE_DOMAINS: frozenset[str] = frozenset({"switch", "input_boolean", "light", "fan"})
MEASURED_ENTITY_DOMAINS: frozenset[str] = frozenset({"sensor"})

ENTITY_ID_PATTERN = re.compile(r"^([a-z][a-z0-9_]*)\.([a-z0-9_]+)$")
KEY_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")
NAME_MAX_LENGTH = 100
MAX_DEVICES = 50

DEFAULT_PRIORITY = 50
DEFAULT_MIN_ON_S = 60
DEFAULT_MIN_OFF_S = 60
DEFAULT_HYSTERESIS_W = 0.0
DEFAULT_HC_FALLBACK = True
DEFAULT_MIN_RUNTIME_24H_S = 0
DEFAULT_MANUAL_GRACE_S = 900


@dataclass(frozen=True, slots=True)
class DeviceSettings:
    """Configured device: the pure DeviceConfig plus adapter metadata."""

    config: DeviceConfig
    name: str
    measured_power_entity: str | None = None


def _check_entity_id(value: object, domains: frozenset[str], field_name: str) -> str:
    if not isinstance(value, str) or len(value) > 255:
        raise ValidationError(f"{field_name} must be an entity id")
    match = ENTITY_ID_PATTERN.fullmatch(value)
    if match is None or match.group(1) not in domains:
        raise ValidationError(f"{field_name} has an unsupported domain")
    return value


def parse_device_entry(key: object, raw: object) -> DeviceSettings:
    """Parse and validate one device entry; raise ValidationError if invalid."""
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise ValidationError("device key must be an opaque identifier")
    if not isinstance(raw, dict):
        raise ValidationError("device entry must be a mapping")

    name_value = raw.get("name")
    if (
        not isinstance(name_value, str)
        or not name_value.strip()
        or len(name_value) > NAME_MAX_LENGTH
    ):
        raise ValidationError("name must be a non-empty bounded string")
    name = name_value.strip()

    entity_id = _check_entity_id(raw.get("entity_id"), CONTROLLABLE_DOMAINS, "entity_id")

    measured_value = raw.get("measured_power_entity")
    measured: str | None = None
    if measured_value is not None:
        measured = _check_entity_id(
            measured_value, MEASURED_ENTITY_DOMAINS, "measured_power_entity"
        )

    flexibility_raw = raw.get("base_flexibility", Flexibility.PREEMPTIBLE.value)
    if isinstance(flexibility_raw, Flexibility):
        flexibility = flexibility_raw
    elif isinstance(flexibility_raw, str):
        try:
            flexibility = Flexibility(flexibility_raw)
        except ValueError as error:
            raise ValidationError("base_flexibility is not a known value") from error
    else:
        raise ValidationError("base_flexibility must be a string")

    power_raw = raw.get("power_w")
    if isinstance(power_raw, bool) or not isinstance(power_raw, (int, float)):
        raise ValidationError("power_w must be a number")
    config = DeviceConfig(
        key=key,
        entity_id=entity_id,
        power_w=float(power_raw),
        priority=raw.get("priority", DEFAULT_PRIORITY),
        min_on_s=raw.get("min_on_s", DEFAULT_MIN_ON_S),
        min_off_s=raw.get("min_off_s", DEFAULT_MIN_OFF_S),
        hysteresis_w=raw.get("hysteresis_w", DEFAULT_HYSTERESIS_W),
        base_flexibility=flexibility,
        hc_fallback=raw.get("hc_fallback", DEFAULT_HC_FALLBACK),
        min_runtime_24h_s=raw.get("min_runtime_24h_s", DEFAULT_MIN_RUNTIME_24H_S),
        manual_grace_s=raw.get("manual_grace_s", DEFAULT_MANUAL_GRACE_S),
    )
    return DeviceSettings(config=config, name=name, measured_power_entity=measured)


def serialize_device(settings: DeviceSettings) -> dict[str, Any]:
    """Serialize one device to a JSON-safe dictionary."""
    config = settings.config
    return {
        "name": settings.name,
        "entity_id": config.entity_id,
        "measured_power_entity": settings.measured_power_entity,
        "power_w": config.power_w,
        "priority": config.priority,
        "min_on_s": config.min_on_s,
        "min_off_s": config.min_off_s,
        "hysteresis_w": config.hysteresis_w,
        "base_flexibility": config.base_flexibility.value,
        "hc_fallback": config.hc_fallback,
        "min_runtime_24h_s": config.min_runtime_24h_s,
        "manual_grace_s": config.manual_grace_s,
    }


def parse_devices_section_with_invalid(
    section: object,
) -> tuple[dict[str, DeviceSettings], list[str]]:
    """Load the devices section element by element, tracking dropped keys (S4)."""
    result: dict[str, DeviceSettings] = {}
    dropped: list[str] = []
    if section is None:
        return result, dropped
    if not isinstance(section, dict):
        _LOGGER.warning("Resetting invalid devices configuration section")
        return result, dropped
    raw_devices = section.get("devices")
    if raw_devices is None:
        return result, dropped
    if not isinstance(raw_devices, dict):
        _LOGGER.warning("Resetting invalid devices configuration section")
        return result, dropped
    seen_entities: set[str] = set()
    for key, raw in raw_devices.items():
        label = key if isinstance(key, str) else "?"
        if len(result) >= MAX_DEVICES:
            _LOGGER.warning("Ignoring device configuration above the limit for key %s", label)
            if isinstance(key, str):
                dropped.append(key)
            continue
        try:
            settings = parse_device_entry(key, raw)
        except _PARSE_ERRORS:
            _LOGGER.warning("Ignoring invalid device configuration for key %s", label)
            if isinstance(key, str):
                dropped.append(key)
            continue
        if settings.config.entity_id in seen_entities:
            _LOGGER.warning(
                "Ignoring device configuration with duplicate entity_id for key %s", label
            )
            if isinstance(key, str):
                dropped.append(key)
            continue
        seen_entities.add(settings.config.entity_id)
        result[key] = settings
    return result, dropped


def parse_devices_section(section: object) -> dict[str, DeviceSettings]:
    """Load the devices section element by element, dropping invalid entries (S4)."""
    result, _dropped = parse_devices_section_with_invalid(section)
    return result


def serialize_devices(devices: Mapping[str, DeviceSettings]) -> dict[str, Any]:
    """Serialize the whole devices configuration section."""
    return {"devices": {key: serialize_device(settings) for key, settings in devices.items()}}


def max_runtime_24h_s() -> int:
    """Expose the bounded runtime window for schema validation."""
    return RUNTIME_WINDOW_S
