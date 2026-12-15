"""Versioned Home Assistant storage with migrations and delayed writes (A32)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)

CONFIG_STORE_KEY = "housemind"
STATE_STORE_KEY = "housemind_state"
CONFIG_VERSION = 2
STATE_VERSION = 2
STORAGE_MINOR_VERSION = 1

CONFIG_SAVE_DELAY_S = 5.0
STATE_SAVE_DELAY_S = 30.0


def default_config() -> dict[str, Any]:
    """Return an empty configuration document."""
    return {"energy": {}, "modules": {}}


def default_state() -> dict[str, Any]:
    """Return an empty state document."""
    return {"devices": {}}


def _migrate_config_data(old_major_version: int, old_data: object) -> dict[str, Any]:
    if not isinstance(old_data, dict):
        return default_config()
    data = dict(old_data)
    if old_major_version <= 1:
        modules_raw = data.get("modules")
        modules: dict[str, Any] = dict(modules_raw) if isinstance(modules_raw, dict) else {}
        legacy_devices = data.pop("devices", None)
        if "devices" not in modules:
            if isinstance(legacy_devices, list):
                converted: dict[str, Any] = {}
                for item in legacy_devices:
                    if isinstance(item, dict) and isinstance(item.get("key"), str):
                        key = item["key"]
                        converted[key] = {
                            name: value for name, value in item.items() if name != "key"
                        }
                modules["devices"] = {"devices": converted}
            elif isinstance(legacy_devices, dict):
                modules["devices"] = {"devices": legacy_devices}
            else:
                modules["devices"] = {"devices": {}}
        data["modules"] = modules
    energy = data.get("energy")
    data["energy"] = energy if isinstance(energy, dict) else {}
    modules_value = data.get("modules")
    data["modules"] = modules_value if isinstance(modules_value, dict) else {}
    return {"energy": data["energy"], "modules": data["modules"]}


def _migrate_state_data(old_major_version: int, old_data: object) -> dict[str, Any]:
    if not isinstance(old_data, dict):
        return default_state()
    data = dict(old_data)
    if old_major_version <= 1 and "states" in data and "devices" not in data:
        states = data.pop("states")
        data["devices"] = states if isinstance(states, dict) else {}
    devices = data.get("devices")
    data["devices"] = devices if isinstance(devices, dict) else {}
    return data


class _ConfigStore(Store[dict[str, Any]]):
    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: object
    ) -> dict[str, Any]:
        _LOGGER.info(
            "Migrating %s storage from version %s to %s",
            self.key,
            old_major_version,
            self.version,
        )
        return _migrate_config_data(old_major_version, old_data)


class _StateStore(Store[dict[str, Any]]):
    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: object
    ) -> dict[str, Any]:
        _LOGGER.info(
            "Migrating %s storage from version %s to %s",
            self.key,
            old_major_version,
            self.version,
        )
        return _migrate_state_data(old_major_version, old_data)


class HousemindStorage:
    """Wrapper around the two House Mind stores (A32)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._config_store: _ConfigStore = _ConfigStore(
            hass,
            CONFIG_VERSION,
            CONFIG_STORE_KEY,
            minor_version=STORAGE_MINOR_VERSION,
        )
        self._state_store: _StateStore = _StateStore(
            hass,
            STATE_VERSION,
            STATE_STORE_KEY,
            minor_version=STORAGE_MINOR_VERSION,
        )
        self.config: dict[str, Any] = default_config()
        self.state: dict[str, Any] = default_state()

    async def async_load(self) -> None:
        """Load both stores, normalizing their top-level shape."""
        loaded_config = await self._config_store.async_load()
        if isinstance(loaded_config, dict):
            energy = loaded_config.get("energy")
            modules = loaded_config.get("modules")
            if loaded_config and "energy" in loaded_config and not isinstance(energy, dict):
                _LOGGER.warning("Resetting invalid energy configuration section")
            if loaded_config and "modules" in loaded_config and not isinstance(modules, dict):
                _LOGGER.warning("Resetting invalid modules configuration section")
            self.config = {
                "energy": energy if isinstance(energy, dict) else {},
                "modules": modules if isinstance(modules, dict) else {},
            }
        loaded_state = await self._state_store.async_load()
        if isinstance(loaded_state, dict):
            devices = loaded_state.get("devices")
            if loaded_state and "devices" in loaded_state and not isinstance(devices, dict):
                _LOGGER.warning("Resetting invalid device state section")
            state = dict(loaded_state)
            state["devices"] = devices if isinstance(devices, dict) else {}
            self.state = state
        else:
            self.state = default_state()

    def async_delay_save_config(self) -> None:
        """Schedule a delayed write of the configuration."""
        self._config_store.async_delay_save(lambda: self.config, CONFIG_SAVE_DELAY_S)

    def async_delay_save_state(self) -> None:
        """Schedule a delayed write of the persisted state."""
        self._state_store.async_delay_save(lambda: self.state, STATE_SAVE_DELAY_S)

    async def async_flush_state(self) -> None:
        """Write the persisted state immediately (periodic or stop flush)."""
        await self._state_store.async_save(self.state)

    async def async_flush(self) -> None:
        """Write both documents immediately (used on unload)."""
        await self._config_store.async_save(self.config)
        await self._state_store.async_save(self.state)
