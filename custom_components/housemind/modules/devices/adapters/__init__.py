"""Home Assistant adapters for the devices module."""

from __future__ import annotations

from .config import (
    CONTROLLABLE_DOMAINS,
    MAX_DEVICES,
    DeviceSettings,
    parse_device_entry,
    parse_devices_section,
    parse_devices_section_with_invalid,
    serialize_device,
    serialize_devices,
)
from .module import FORCE_MAX_S, STATE_SAVE_INTERVAL_S, DevicesModule
from .state import (
    load_device_states,
    load_persisted_states,
    parse_device_state,
    parse_device_state_with_override,
    serialize_device_state,
)

__all__ = [
    "CONTROLLABLE_DOMAINS",
    "FORCE_MAX_S",
    "MAX_DEVICES",
    "STATE_SAVE_INTERVAL_S",
    "DeviceSettings",
    "DevicesModule",
    "load_device_states",
    "load_persisted_states",
    "parse_device_entry",
    "parse_device_state",
    "parse_device_state_with_override",
    "parse_devices_section",
    "parse_devices_section_with_invalid",
    "serialize_device",
    "serialize_device_state",
    "serialize_devices",
]
