"""WebSocket admin commands for House Mind (S2, S3, S5, S9, S10)."""

from __future__ import annotations

import logging
import math
from typing import Any

import voluptuous as vol
from homeassistant.components.websocket_api import async_register_command
from homeassistant.components.websocket_api.const import ERR_INVALID_FORMAT, ERR_NOT_FOUND
from homeassistant.components.websocket_api.decorators import (
    async_response,
    require_admin,
    websocket_command,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ..const import DOMAIN
from ..core.contract import Flexibility
from ..core.validation import (
    MAX_DURATION_S,
    MAX_POWER_W,
    MAX_PRIORITY,
    MIN_PRIORITY,
    ValidationError,
)
from ..modules.devices.adapters.config import (
    CONTROLLABLE_DOMAINS,
    KEY_PATTERN,
    NAME_MAX_LENGTH,
    max_runtime_24h_s,
)
from . import ids
from .coordinator import HousemindCoordinator
from .energy import ENERGY_ENTITY_FIELDS, OFFPEAK_ENTITY_DOMAINS, POWER_ENTITY_DOMAINS

_LOGGER = logging.getLogger(__name__)
_VALIDATION_ERRORS = (ValidationError, ValueError)

_DEVICE_ENTITY_FIELDS = ("entity_id", "measured_power_entity")


def _validate_entity_id(value: Any, domains: frozenset[str]) -> str:
    if not isinstance(value, str):
        raise vol.Invalid("entity id must be a string")
    domain, separator, object_id = value.partition(".")
    if not separator or domain not in domains or not object_id:
        raise vol.Invalid("entity domain is not allowed")
    return value


def _bounded_number(minimum: float, maximum: float) -> Any:
    def _validate(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise vol.Invalid("value must be a number")
        number = float(value)
        if not math.isfinite(number):
            raise vol.Invalid("value must be finite")
        if number < minimum or number > maximum:
            raise vol.Invalid("value out of bounds")
        return number

    return _validate


def _bounded_int(minimum: int, maximum: int) -> Any:
    def _validate(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise vol.Invalid("value must be an integer")
        if value < minimum or value > maximum:
            raise vol.Invalid("value out of bounds")
        return value

    return _validate


def _strict_bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise vol.Invalid("value must be a boolean")
    return value


def _device_name(value: Any) -> str:
    if not isinstance(value, str):
        raise vol.Invalid("name must be a string")
    stripped = value.strip()
    if not stripped or len(stripped) > NAME_MAX_LENGTH:
        raise vol.Invalid("name length out of bounds")
    return stripped


def _device_key(value: Any) -> str:
    if not isinstance(value, str) or not KEY_PATTERN.fullmatch(value):
        raise vol.Invalid("key is invalid")
    return value


def _flexibility(value: Any) -> str:
    if not isinstance(value, str) or value not in {item.value for item in Flexibility}:
        raise vol.Invalid("base_flexibility is invalid")
    return value


def _mode(value: Any) -> str:
    if value not in ("estimated", "grid"):
        raise vol.Invalid("mode is invalid")
    return str(value)


def _sensor_entity(value: Any) -> str:
    return _validate_entity_id(value, POWER_ENTITY_DOMAINS)


def _offpeak_entity(value: Any) -> str:
    return _validate_entity_id(value, OFFPEAK_ENTITY_DOMAINS)


def _controllable_entity(value: Any) -> str:
    return _validate_entity_id(value, CONTROLLABLE_DOMAINS)


_ENERGY_SCHEMA_FIELDS: dict[Any, Any] = {
    vol.Optional("solar_power"): vol.Any(None, _sensor_entity),
    vol.Optional("load_power"): vol.Any(None, _sensor_entity),
    vol.Optional("grid_power"): vol.Any(None, _sensor_entity),
    vol.Optional("battery_power"): vol.Any(None, _sensor_entity),
    vol.Optional("battery_soc"): vol.Any(None, _sensor_entity),
    vol.Optional("offpeak_entity"): vol.Any(None, _offpeak_entity),
    vol.Optional("mode"): _mode,
    vol.Optional("margin_w"): _bounded_number(0.0, MAX_POWER_W),
    vol.Optional("soc_min"): _bounded_number(0.0, 100.0),
    vol.Optional("allow_discharge"): _strict_bool,
    vol.Optional("battery_use_cap"): _strict_bool,
    vol.Optional("discharge_cap_w"): _bounded_number(0.0, MAX_POWER_W),
    vol.Optional("charge_deadband_w"): _bounded_number(0.0, MAX_POWER_W),
    vol.Optional("grid_max_w"): vol.Any(None, _bounded_number(0.0, MAX_POWER_W)),
    vol.Optional("fail_safe"): _strict_bool,
    vol.Optional("max_age_s"): _bounded_number(0.0, float(MAX_DURATION_S)),
}

_DEVICE_FIELDS: dict[str, Any] = {
    "name": _device_name,
    "entity_id": _controllable_entity,
    "measured_power_entity": vol.Any(None, _sensor_entity),
    "power_w": _bounded_number(0.0, MAX_POWER_W),
    "priority": _bounded_int(MIN_PRIORITY, MAX_PRIORITY),
    "min_on_s": _bounded_int(0, MAX_DURATION_S),
    "min_off_s": _bounded_int(0, MAX_DURATION_S),
    "hysteresis_w": _bounded_number(0.0, MAX_POWER_W),
    "base_flexibility": _flexibility,
    "hc_fallback": _strict_bool,
    "min_runtime_24h_s": _bounded_int(0, max_runtime_24h_s()),
    "manual_grace_s": _bounded_int(0, MAX_DURATION_S),
}


def _runtime(hass: HomeAssistant) -> Any | None:
    return hass.data.get(DOMAIN)


def _coordinator(
    hass: HomeAssistant, connection: Any, msg: dict[str, Any]
) -> HousemindCoordinator | None:
    runtime = _runtime(hass)
    coordinator = getattr(runtime, "coordinator", None)
    if coordinator is None:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "House Mind is not loaded")
        return None
    return coordinator  # type: ignore[no-any-return]


def _entity_exists(hass: HomeAssistant, entity_id: str) -> bool:
    if hass.states.get(entity_id) is not None:
        return True
    registry = er.async_get(hass)
    return registry.async_get(entity_id) is not None


def _check_entities(
    hass: HomeAssistant,
    connection: Any,
    msg: dict[str, Any],
    field_names: tuple[str, ...],
) -> bool:
    for field_name in field_names:
        if field_name not in msg:
            continue
        entity_id = msg[field_name]
        if entity_id is None:
            continue
        if not isinstance(entity_id, str) or not _entity_exists(hass, entity_id):
            connection.send_error(msg["id"], ERR_INVALID_FORMAT, "Unknown or unsupported entity")
            return False
    return True


@websocket_command({vol.Required("type"): "housemind/config/get"})
@require_admin
@async_response
async def websocket_get_config(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    module = coordinator.devices_module
    devices = module.list_devices() if module is not None else []
    connection.send_result(
        msg["id"],
        {
            "energy": coordinator.energy_settings.to_dict(),
            "devices": devices,
        },
    )


@websocket_command(
    {
        vol.Required("type"): "housemind/energy/set",
        **_ENERGY_SCHEMA_FIELDS,
    }
)
@require_admin
@async_response
async def websocket_set_energy(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    if not _check_entities(hass, connection, msg, ENERGY_ENTITY_FIELDS):
        return
    changes = {name: msg[name] for name in ENERGY_ENTITY_FIELDS if name in msg}
    for name in (
        "mode",
        "margin_w",
        "soc_min",
        "allow_discharge",
        "battery_use_cap",
        "discharge_cap_w",
        "charge_deadband_w",
        "grid_max_w",
        "fail_safe",
        "max_age_s",
    ):
        if name in msg:
            changes[name] = msg[name]
    settings = await coordinator.async_update_energy(changes)
    connection.send_result(msg["id"], {"energy": settings.to_dict()})


@websocket_command({vol.Required("type"): "housemind/devices/list"})
@require_admin
@async_response
async def websocket_list_devices(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    module = coordinator.devices_module
    connection.send_result(
        msg["id"], {"devices": module.list_devices() if module is not None else []}
    )


_ADD_SCHEMA: dict[Any, Any] = {
    vol.Required("type"): "housemind/devices/add",
    vol.Required("name"): _device_name,
    vol.Required("entity_id"): _controllable_entity,
    vol.Required("power_w"): _bounded_number(0.0, MAX_POWER_W),
}
for _field_name, _validator in _DEVICE_FIELDS.items():
    if _field_name not in {"name", "entity_id", "power_w"}:
        _ADD_SCHEMA[vol.Optional(_field_name)] = _validator


@websocket_command(_ADD_SCHEMA)
@require_admin
@async_response
async def websocket_add_device(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    if not _check_entities(hass, connection, msg, _DEVICE_ENTITY_FIELDS):
        return
    module = coordinator.devices_module
    if module is None:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Devices module is unavailable")
        return
    payload = {name: msg[name] for name in _DEVICE_FIELDS if name in msg}
    key = ids.generate_key()
    attempts = 0
    while module.get_settings(key) is not None and attempts < 10:
        key = ids.generate_key()
        attempts += 1
    try:
        result = await coordinator.async_add_device(key, payload)
    except _VALIDATION_ERRORS:
        connection.send_error(msg["id"], ERR_INVALID_FORMAT, "Invalid device configuration")
        return
    connection.send_result(msg["id"], {"device": result})


_UPDATE_SCHEMA: dict[Any, Any] = {
    vol.Required("type"): "housemind/devices/update",
    vol.Required("key"): _device_key,
}
for _field_name, _validator in _DEVICE_FIELDS.items():
    _UPDATE_SCHEMA[vol.Optional(_field_name)] = _validator


@websocket_command(_UPDATE_SCHEMA)
@require_admin
@async_response
async def websocket_update_device(
    hass: HomeAssistant, connection: Any, msg: dict[str, Any]
) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    if not _check_entities(hass, connection, msg, _DEVICE_ENTITY_FIELDS):
        return
    if coordinator.devices_module is None:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Devices module is unavailable")
        return
    key = msg["key"]
    changes = {name: msg[name] for name in _DEVICE_FIELDS if name in msg}
    try:
        result = await coordinator.async_update_device(key, changes)
    except KeyError:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Unknown device")
        return
    except _VALIDATION_ERRORS:
        connection.send_error(msg["id"], ERR_INVALID_FORMAT, "Invalid device configuration")
        return
    connection.send_result(msg["id"], {"device": result})


@websocket_command(
    {
        vol.Required("type"): "housemind/devices/remove",
        vol.Required("key"): _device_key,
    }
)
@require_admin
@async_response
async def websocket_remove_device(
    hass: HomeAssistant, connection: Any, msg: dict[str, Any]
) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    if coordinator.devices_module is None:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Devices module is unavailable")
        return
    key = msg["key"]
    try:
        await coordinator.async_remove_device(key)
    except KeyError:
        connection.send_error(msg["id"], ERR_NOT_FOUND, "Unknown device")
        return
    connection.send_result(msg["id"], {"removed": key})


@websocket_command({vol.Required("type"): "housemind/plan/get"})
@require_admin
@async_response
async def websocket_get_plan(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    payload = dict(coordinator.plan_attributes)
    payload["granted_consumers"] = coordinator.granted_count
    connection.send_result(msg["id"], payload)


COMMANDS = (
    websocket_get_config,
    websocket_set_energy,
    websocket_list_devices,
    websocket_add_device,
    websocket_update_device,
    websocket_remove_device,
    websocket_get_plan,
)


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register every House Mind WebSocket command."""
    for handler in COMMANDS:
        async_register_command(hass, handler)


__all__ = ["async_register_websocket_commands"]
