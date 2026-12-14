"""Home Assistant adapter for the devices consumer module (A12, A21)."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol, cast

from homeassistant.const import ATTR_ENTITY_ID, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from ....core.contract import Demand, Grant
from ....core.validation import (
    MAX_POWER_W,
    ValidationError,
    validate_age,
    validate_number,
)
from ..logic import (
    Action,
    DeviceState,
    Override,
    build_demand,
    decide_action,
    detect_manual_action,
    update_runtime,
)
from .config import (
    DeviceSettings,
    parse_device_entry,
    parse_devices_section,
    serialize_device,
    serialize_devices,
)
from .state import load_device_states, serialize_device_state

_LOGGER = logging.getLogger(__name__)
_CONVERSION_ERRORS = (TypeError, ValueError)

MODULE_ID = "devices"
INTERVAL_S = 10.0
MEASURED_POWER_MAX_AGE_S = 60.0


class StorageProtocol(Protocol):
    """Minimal storage interface used by the adapter (A13)."""

    config: dict[str, Any]
    state: dict[str, Any]

    def async_delay_save_config(self) -> None: ...

    def async_delay_save_state(self) -> None: ...


class DevicesModule:
    """ConsumerModule implementation driving configured devices."""

    def __init__(self) -> None:
        self._hass: HomeAssistant | None = None
        self._storage: StorageProtocol | None = None
        self._devices: dict[str, DeviceSettings] = {}
        self._states: dict[str, DeviceState] = {}
        self._demands: dict[str, Demand] = {}
        self._grants: dict[str, Grant] = {}
        self._actions: dict[str, Action] = {}

    @property
    def module_id(self) -> str:
        return MODULE_ID

    @property
    def interval_s(self) -> float:
        return INTERVAL_S

    def bind_storage(self, storage: StorageProtocol) -> None:
        """Attach the shared House Mind storage before setup."""
        self._storage = storage

    async def async_setup(self, host: object) -> None:
        """Load configured devices and persisted state from storage."""
        self._hass = cast(HomeAssistant, host)
        if self._storage is None:
            raise RuntimeError("devices module requires bound storage")
        config = self._storage.config
        modules = config.get("modules")
        section = modules.get("devices") if isinstance(modules, dict) else None
        self._devices = parse_devices_section(section)
        raw_states = self._storage.state.get("devices")
        self._states = load_device_states(list(self._devices), raw_states)
        self._demands = {}
        self._grants = {}
        self._actions = {}
        self._write_devices_section()
        self._persist_states()

    async def async_unload(self) -> None:
        """Persist runtime state and release the Home Assistant reference."""
        self._persist_states()
        self._hass = None

    def prepare(self, now: datetime) -> None:
        """Read observed states, detect manual actions and update runtime counters."""
        if self._hass is None:
            return
        for key, settings in self._devices.items():
            state = self._states.get(key, DeviceState())
            observed = self._hass.states.get(settings.config.entity_id)
            observed_on = observed is not None and observed.state == STATE_ON
            measured = self._read_measured_power(settings.measured_power_entity, now)
            try:
                detected = detect_manual_action(settings.config, state, observed_on, now)
                runtime_input = detected
                if runtime_input.last_change_at is None and runtime_input.runtime_segments:
                    runtime_input = replace(
                        runtime_input,
                        last_change_at=runtime_input.runtime_segments[-1].start,
                    )
                state = update_runtime(runtime_input, observed_on, now)
            except ValidationError:
                _LOGGER.warning("Resetting invalid runtime state for device key %s", key)
                state = update_runtime(DeviceState(), observed_on, now)
            state = replace(state, measured_power_w=measured if observed_on else None)
            self._states[key] = state
        self._persist_states()

    def active_power_w(self, now: datetime) -> float:
        """Power currently consumed by active managed devices (A14)."""
        del now
        total = 0.0
        for key, settings in self._devices.items():
            state = self._states.get(key)
            if state is None or not state.is_on:
                continue
            if state.measured_power_w is not None:
                total += state.measured_power_w
            else:
                total += settings.config.power_w
        return total

    def declare(self, now: datetime) -> list[Demand]:
        """Declare one Demand per configured device."""
        offpeak = self._offpeak_active()
        demands: list[Demand] = []
        for key, settings in self._devices.items():
            state = self._states.get(key, DeviceState())
            try:
                demand = build_demand(settings.config, state, offpeak, now)
            except ValidationError:
                _LOGGER.warning("Skipping invalid demand for device key %s", key)
                self._demands.pop(key, None)
                continue
            self._demands[key] = demand
            demands.append(demand)
        for stale_key in list(self._demands):
            if stale_key not in self._devices:
                del self._demands[stale_key]
        return demands

    def apply(self, grants: list[Grant], now: datetime) -> None:
        """Decide and execute actions for the received grants."""
        by_key = {grant.key: grant for grant in grants}
        for key, settings in self._devices.items():
            grant = by_key.get(key)
            if grant is None:
                continue
            self._grants[key] = grant
            state = self._states.get(key, DeviceState())
            try:
                action = decide_action(settings.config, state, grant, now)
            except ValidationError:
                _LOGGER.warning("Ignoring invalid grant for device key %s", key)
                continue
            self._actions[key] = action
            if action is Action.NONE:
                continue
            commanded_on = action is Action.TURN_ON
            self._states[key] = replace(
                state,
                last_command_at=now,
                last_commanded_on=commanded_on,
            )
            self._schedule_action(settings.config.entity_id, action)
        self._persist_states()
        if self._storage is not None:
            self._storage.async_delay_save_state()

    def plan_metadata(self) -> dict[str, dict[str, object]]:
        """Expose name, priority, demand flexibility and requested power for the plan."""
        metadata: dict[str, dict[str, object]] = {}
        for key, settings in self._devices.items():
            demand = self._demands.get(key)
            if demand is not None:
                flexibility = demand.flexibility.value
                power_w = float(demand.power_w)
            else:
                flexibility = settings.config.base_flexibility.value
                power_w = float(settings.config.power_w)
            metadata[key] = {
                "name": settings.name,
                "priority": settings.config.priority,
                "flexibility": flexibility,
                "power_w": power_w,
            }
        return metadata

    def device_keys(self) -> list[str]:
        return list(self._devices)

    def get_settings(self, key: str) -> DeviceSettings | None:
        return self._devices.get(key)

    def get_state(self, key: str) -> DeviceState | None:
        return self._states.get(key)

    def get_grant(self, key: str) -> Grant | None:
        return self._grants.get(key)

    def get_demand(self, key: str) -> Demand | None:
        return self._demands.get(key)

    def list_devices(self) -> list[dict[str, Any]]:
        """Return the serialized device configurations in stable order."""
        return [
            {"key": key, **serialize_device(settings)} for key, settings in self._devices.items()
        ]

    def add_device(self, key: str, raw: dict[str, Any]) -> DeviceSettings:
        """Validate and add a device configuration entry."""
        if self._storage is None:
            raise RuntimeError("devices module requires bound storage")
        if key in self._devices:
            raise ValidationError("device key already exists")
        settings = parse_device_entry(key, raw)
        self._devices[key] = settings
        self._states[key] = DeviceState()
        self._write_devices_section()
        self._persist_states()
        self._storage.async_delay_save_config()
        self._storage.async_delay_save_state()
        return settings

    def update_device(self, key: str, changes: dict[str, Any]) -> DeviceSettings:
        """Merge partial changes into an existing device configuration."""
        if self._storage is None:
            raise RuntimeError("devices module requires bound storage")
        existing = self._devices.get(key)
        if existing is None:
            raise KeyError(key)
        merged = serialize_device(existing)
        for field_name, value in changes.items():
            if field_name == "key":
                raise ValidationError("device key cannot be changed")
            merged[field_name] = value
        settings = parse_device_entry(key, merged)
        self._devices[key] = settings
        self._write_devices_section()
        self._storage.async_delay_save_config()
        return settings

    def remove_device(self, key: str) -> None:
        """Remove a device configuration and its runtime state."""
        if self._storage is None:
            raise RuntimeError("devices module requires bound storage")
        if key not in self._devices:
            raise KeyError(key)
        del self._devices[key]
        self._states.pop(key, None)
        self._demands.pop(key, None)
        self._grants.pop(key, None)
        self._actions.pop(key, None)
        self._write_devices_section()
        self._persist_states()
        self._storage.async_delay_save_config()
        self._storage.async_delay_save_state()

    def set_override(self, key: str, option: str) -> None:
        """Persist the manual force selection of one device."""
        if self._storage is None:
            raise RuntimeError("devices module requires bound storage")
        if key not in self._devices:
            raise KeyError(key)
        try:
            override = Override(option)
        except ValueError as error:
            raise ValidationError("override is not a known value") from error
        state = self._states.get(key, DeviceState())
        self._states[key] = replace(state, override=override)
        self._persist_states()
        self._storage.async_delay_save_state()

    def _write_devices_section(self) -> None:
        if self._storage is None:
            return
        config = self._storage.config
        modules = config.get("modules")
        if not isinstance(modules, dict):
            modules = {}
            config["modules"] = modules
        modules["devices"] = serialize_devices(self._devices)

    def _persist_states(self) -> None:
        if self._storage is None:
            return
        state = self._storage.state
        state["devices"] = {
            key: serialize_device_state(device_state) for key, device_state in self._states.items()
        }

    def _offpeak_active(self) -> bool:
        if self._storage is None:
            return False
        energy = self._storage.config.get("energy")
        if not isinstance(energy, dict):
            return False
        entity_id = energy.get("offpeak_entity")
        if not isinstance(entity_id, str):
            return False
        domain = entity_id.partition(".")[0]
        if domain not in ("binary_sensor", "input_boolean", "schedule"):
            return False
        if self._hass is None:
            return False
        state = self._hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return False
        return state.state == STATE_ON

    def _read_measured_power(self, entity_id: str | None, now: datetime) -> float | None:
        if entity_id is None or self._hass is None:
            return None
        state = self._hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        timestamp = state.last_updated
        if timestamp is None:
            return None
        try:
            value = float(state.state)
        except _CONVERSION_ERRORS:
            return None
        try:
            number = validate_number(
                value,
                minimum=0.0,
                maximum=MAX_POWER_W,
                name="measured_power_w",
            )
            validate_age(
                timestamp,
                now,
                max_age_s=MEASURED_POWER_MAX_AGE_S,
                name="measured_power_at",
            )
        except ValidationError:
            return None
        return number

    def _schedule_action(self, entity_id: str, action: Action) -> None:
        hass = self._hass
        if hass is None:
            return
        service = "turn_on" if action is Action.TURN_ON else "turn_off"

        async def _call() -> None:
            try:
                await hass.services.async_call(
                    "homeassistant",
                    service,
                    {ATTR_ENTITY_ID: entity_id},
                    blocking=False,
                )
            except Exception:
                _LOGGER.exception("Failed to call homeassistant.%s", service)

        hass.async_create_task(_call())
