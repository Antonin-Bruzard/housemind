"""Select entities for manual device forcing (A35, S9)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ha import ids
from .ha.coordinator import HousemindCoordinator
from .ha.entity import HousemindEntity, device_info_for, setup_dynamic_device_entities
from .modules.devices.logic import Override

_LOGGER = logging.getLogger(__name__)

FORCE_OPTIONS = [override.value for override in Override]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[Any],
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the per-device force select entities."""
    coordinator: HousemindCoordinator = entry.runtime_data.coordinator
    setup_dynamic_device_entities(
        hass,
        entry,
        coordinator,
        "select",
        async_add_entities,
        lambda key: [DeviceForceSelect(coordinator, key)],
    )


class DeviceForceSelect(HousemindEntity, SelectEntity):
    """Manual force mode of one device: auto / on / off."""

    _attr_icon = "mdi:tune-variant"

    def __init__(self, coordinator: HousemindCoordinator, key: str) -> None:
        super().__init__(
            coordinator,
            unique_id=ids.device_unique_id(key, "force"),
            translation_key="force",
            platform_domain="select",
            device_info=device_info_for(coordinator, key),
        )
        self._key = key

    @property
    def options(self) -> list[str]:
        return list(FORCE_OPTIONS)

    @property
    def current_option(self) -> str:
        state = self.coordinator.get_device_state(self._key)
        if state is None:
            return Override.AUTO.value
        return str(state.override.value)

    async def async_select_option(self, option: str) -> None:
        if option not in FORCE_OPTIONS:
            raise ValueError(f"unsupported force option: {option}")
        try:
            await self.coordinator.async_set_override(self._key, option)
        except KeyError:
            _LOGGER.debug("Ignoring force change for a removed device")
            return
        self.async_write_ha_state()
