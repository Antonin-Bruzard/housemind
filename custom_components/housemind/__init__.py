"""House Mind integration setup and unload."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .core.allocator import Arbiter
from .core.contract import ConsumerModule
from .ha.modules import MODULES


@dataclass
class HousemindRuntime:
    """Runtime objects attached to the config entry."""

    arbiter: Arbiter
    modules: list[ConsumerModule]


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[HousemindRuntime]
) -> bool:
    """Set up House Mind from a config entry."""
    modules: list[ConsumerModule] = [module_cls() for module_cls in MODULES]
    for module in modules:
        await module.async_setup(hass)
    entry.runtime_data = HousemindRuntime(arbiter=Arbiter(), modules=modules)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ConfigEntry[HousemindRuntime]
) -> bool:
    """Unload House Mind and every registered module."""
    runtime = entry.runtime_data
    for module in reversed(runtime.modules):
        await module.async_unload()
    return True
