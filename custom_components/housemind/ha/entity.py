"""Base entity and hot add/remove support for House Mind platforms (A33, A35)."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ..const import DOMAIN, NAME
from . import ids
from .coordinator import SIGNAL_DEVICES_CHANGED, HousemindCoordinator

_LOGGER = logging.getLogger(__name__)

EntityFactory = Callable[[str], list[Entity]]
CORE_DEVICE_IDENTIFIER = "core"


def core_device_info() -> DeviceInfo:
    """Device information for the core House Mind device."""
    return DeviceInfo(
        identifiers={(DOMAIN, CORE_DEVICE_IDENTIFIER)},
        translation_key="core",
        manufacturer=NAME,
    )


def appliance_device_info(key: str, name: str) -> DeviceInfo:
    """Device information for one appliance, keyed by its opaque key."""
    return DeviceInfo(identifiers={(DOMAIN, key)}, name=name, manufacturer=NAME)


def device_info_for(coordinator: HousemindCoordinator, key: str) -> DeviceInfo:
    settings = coordinator.get_device_settings(key)
    name = settings.name if settings is not None else key
    return appliance_device_info(key, name)


def remove_device_entities_from_registry(hass: HomeAssistant, key: str) -> None:
    """Remove only the entities and device owned by one device key (A33)."""
    owned = set(ids.device_unique_ids(key))
    registry = er.async_get(hass)
    for entry in list(registry.entities.values()):
        if entry.platform == DOMAIN and entry.unique_id in owned:
            entity_id = entry.entity_id
            registry.async_remove(entity_id)
            if hass.states.get(entity_id) is not None:
                hass.states.async_remove(entity_id)
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_device(identifiers={(DOMAIN, key)})
    if device is not None:
        device_registry.async_remove_device(device.id)


class HousemindEntity(CoordinatorEntity[HousemindCoordinator]):
    """Common base: unique_id from ha/ids.py and suggested entity_id."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: HousemindCoordinator,
        *,
        unique_id: str,
        translation_key: str,
        platform_domain: str,
        device_info: DeviceInfo | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id
        self._attr_translation_key = translation_key
        self.entity_id = f"{platform_domain}.{unique_id}"
        self._device_info = device_info if device_info is not None else core_device_info()

    @property
    def device_info(self) -> DeviceInfo:
        return self._device_info


async def _async_remove_device_entities(
    hass: HomeAssistant,
    platform_domain: str,
    key: str,
    entities: list[Entity],
) -> None:
    del platform_domain
    remove_device_entities_from_registry(hass, key)
    for entity in entities:
        with contextlib.suppress(Exception):
            await entity.async_remove(force_remove=True)


@callback
def setup_dynamic_device_entities(
    hass: HomeAssistant,
    entry: ConfigEntry[object],
    coordinator: HousemindCoordinator,
    platform_domain: str,
    async_add_entities: AddEntitiesCallback,
    factory: EntityFactory,
) -> None:
    """Create per-device entities now and keep them in sync with config changes."""
    known: dict[str, list[Entity]] = {}

    def _create(keys: list[str]) -> None:
        created: list[Entity] = []
        for key in keys:
            entities = factory(key)
            known[key] = entities
            created.extend(entities)
        if created:
            async_add_entities(created)

    _create(sorted(coordinator.device_keys()))

    @callback
    def _sync() -> None:
        current = set(coordinator.device_keys())
        added = sorted(current - set(known))
        removed = sorted(set(known) - current)
        if added:
            _create(added)
        for key in removed:
            entities = known.pop(key, [])
            hass.async_create_task(
                _async_remove_device_entities(hass, platform_domain, key, entities)
            )

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_DEVICES_CHANGED, _sync))
