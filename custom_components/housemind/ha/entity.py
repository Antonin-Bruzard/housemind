"""Base entity and hot add/remove support for House Mind platforms (A33, A35)."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ..const import DOMAIN
from . import ids
from .coordinator import SIGNAL_DEVICES_CHANGED, HousemindCoordinator

_LOGGER = logging.getLogger(__name__)

EntityFactory = Callable[[str], list[Entity]]


class HousemindEntity(CoordinatorEntity[HousemindCoordinator]):
    """Common base: unique_id from ha/ids.py and suggested entity_id."""

    def __init__(
        self,
        coordinator: HousemindCoordinator,
        *,
        unique_id: str,
        translation_key: str,
        platform_domain: str,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id
        self._attr_translation_key = translation_key
        self.entity_id = f"{platform_domain}.{unique_id}"


async def _async_remove_device_entities(
    hass: HomeAssistant,
    platform_domain: str,
    key: str,
    entities: list[Entity],
) -> None:
    registry = er.async_get(hass)
    for unique_id in ids.device_unique_ids(key):
        entity_id = registry.async_get_entity_id(platform_domain, DOMAIN, unique_id)
        if entity_id is not None:
            registry.async_remove(entity_id)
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
