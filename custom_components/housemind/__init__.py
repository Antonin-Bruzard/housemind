"""House Mind integration setup and unload."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .core.allocator import Arbiter
from .core.contract import ConsumerModule
from .ha.modules import MODULES

_LOGGER = logging.getLogger(__name__)


@dataclass
class HousemindRuntime:
    """Runtime objects attached to the config entry."""

    arbiter: Arbiter
    modules: list[ConsumerModule]


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[HousemindRuntime]
) -> bool:
    """Set up House Mind from a config entry, rolling back started modules on error."""
    modules: list[ConsumerModule] = [module_cls() for module_cls in MODULES]
    started: list[ConsumerModule] = []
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
        return False
    entry.runtime_data = HousemindRuntime(arbiter=Arbiter(), modules=modules)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ConfigEntry[HousemindRuntime]
) -> bool:
    """Unload House Mind and every registered module, continuing on module errors."""
    runtime = entry.runtime_data
    for module in reversed(runtime.modules):
        try:
            await module.async_unload()
        except Exception:
            _LOGGER.exception("Module %s failed to unload", module.module_id)
    return True
