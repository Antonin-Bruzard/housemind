"""House Mind integration setup and unload."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .core.allocator import Arbiter
from .core.contract import ConsumerModule
from .ha.card import async_register_card
from .ha.coordinator import HousemindCoordinator
from .ha.entity import remove_device_entities_from_registry
from .ha.modules import MODULES
from .ha.storage import HousemindStorage
from .ha.websocket import async_register_websocket_commands

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SELECT]


@dataclass
class HousemindRuntime:
    """Runtime objects attached to the config entry."""

    arbiter: Arbiter
    modules: list[ConsumerModule]
    storage: HousemindStorage
    coordinator: HousemindCoordinator
    platforms_loaded: bool = False


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[HousemindRuntime]) -> bool:
    """Set up House Mind from a config entry, rolling back started modules on error."""
    storage = HousemindStorage(hass)
    await storage.async_load()
    arbiter = Arbiter()
    modules: list[ConsumerModule] = [module_cls() for module_cls in MODULES]
    started: list[ConsumerModule] = []

    runtime = HousemindRuntime(
        arbiter=arbiter,
        modules=modules,
        storage=storage,
        coordinator=None,  # type: ignore[arg-type]
    )
    hass.data[DOMAIN] = runtime
    coordinator = HousemindCoordinator(hass, entry, storage, arbiter, modules)
    runtime.coordinator = coordinator

    for module in modules:
        binder = getattr(module, "bind_storage", None)
        if binder is not None:
            binder(storage)

    try:
        for module in modules:
            await module.async_setup(hass)
            started.append(module)
    except Exception:
        _LOGGER.exception("Module setup failed, rolling back started modules")
        for module in reversed(started):
            try:
                await module.async_unload()
            except Exception:
                _LOGGER.exception("Module %s failed to unload during rollback", module.module_id)
        hass.data.pop(DOMAIN, None)
        return False

    for module in modules:
        dropped_getter = getattr(module, "dropped_device_keys", None)
        if callable(dropped_getter):
            for key in dropped_getter():
                remove_device_entities_from_registry(hass, key)

    entry.runtime_data = runtime
    async_register_websocket_commands(hass)
    await async_register_card(hass)
    await coordinator.async_refresh()
    if entry.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS):
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        runtime.platforms_loaded = True
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[HousemindRuntime]) -> bool:
    """Unload House Mind and every registered module, continuing on module errors."""
    runtime = entry.runtime_data
    unloaded = True
    if runtime.platforms_loaded:
        unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await runtime.coordinator.async_shutdown()
    for module in reversed(runtime.modules):
        try:
            await module.async_unload()
        except Exception:
            _LOGGER.exception("Module %s failed to unload", module.module_id)
    await runtime.storage.async_flush()
    hass.data.pop(DOMAIN, None)
    return unloaded
