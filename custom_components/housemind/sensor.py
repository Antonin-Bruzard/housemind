"""Sensors published by House Mind (A35)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPower, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .core.contract import Reason
from .ha import ids
from .ha.coordinator import HousemindCoordinator
from .ha.entity import HousemindEntity, device_info_for, setup_dynamic_device_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[Any],
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the core and per-device sensors."""
    coordinator: HousemindCoordinator = entry.runtime_data.coordinator
    async_add_entities(
        [
            AvailablePowerSensor(coordinator),
            BaseLoadSensor(coordinator),
            GridImportSensor(coordinator),
            EnergyPlanSensor(coordinator),
        ]
    )
    setup_dynamic_device_entities(
        hass,
        entry,
        coordinator,
        "sensor",
        async_add_entities,
        lambda key: [
            GrantedPowerSensor(coordinator, key),
            RuntimeTodaySensor(coordinator, key),
            DeviceDecisionSensor(coordinator, key),
        ],
    )


class _CoreEnergySensor(HousemindEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: HousemindCoordinator, suffix: str) -> None:
        super().__init__(
            coordinator,
            unique_id=ids.energy_unique_id(suffix),
            translation_key=suffix,
            platform_domain="sensor",
        )

    def _value(self) -> float | None:
        data = self.coordinator.data
        if data is None or not data.budget.valid:
            return None
        return self._budget_value(data.budget)

    def _budget_value(self, budget: Any) -> float | None:
        raise NotImplementedError

    @property
    def native_value(self) -> float | None:
        return self._value()


class AvailablePowerSensor(_CoreEnergySensor):
    def __init__(self, coordinator: HousemindCoordinator) -> None:
        super().__init__(coordinator, "available_power")
        self._attr_icon = "mdi:battery-plus-variant"

    def _budget_value(self, budget: Any) -> float | None:
        return float(budget.available_w)


class BaseLoadSensor(_CoreEnergySensor):
    def __init__(self, coordinator: HousemindCoordinator) -> None:
        super().__init__(coordinator, "base_load")
        self._attr_icon = "mdi:home-lightning-bolt"

    def _budget_value(self, budget: Any) -> float | None:
        return float(budget.base_load_w)


class GridImportSensor(_CoreEnergySensor):
    def __init__(self, coordinator: HousemindCoordinator) -> None:
        super().__init__(coordinator, "grid_import")
        self._attr_icon = "mdi:transmission-tower"

    def _budget_value(self, budget: Any) -> float | None:
        return float(budget.grid_import_w)


class EnergyPlanSensor(HousemindEntity, SensorEntity):
    """Plan contract read by the energy card (1d)."""

    _attr_icon = "mdi:chart-donut-variant"
    _attr_unrecorded_attributes = frozenset({"consumers", "sources"})

    def __init__(self, coordinator: HousemindCoordinator) -> None:
        super().__init__(
            coordinator,
            unique_id=ids.energy_unique_id("plan"),
            translation_key="plan",
            platform_domain="sensor",
        )

    @property
    def native_value(self) -> int:
        return self.coordinator.granted_count

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self.coordinator.plan_attributes)


class _DeviceSensor(HousemindEntity, SensorEntity):
    def __init__(self, coordinator: HousemindCoordinator, key: str, suffix: str) -> None:
        super().__init__(
            coordinator,
            unique_id=ids.device_unique_id(key, suffix),
            translation_key=suffix,
            platform_domain="sensor",
            device_info=device_info_for(coordinator, key),
        )
        self._key = key


class GrantedPowerSensor(_DeviceSensor):
    _attr_icon = "mdi:flash"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: HousemindCoordinator, key: str) -> None:
        super().__init__(coordinator, key, "granted_power")

    @property
    def native_value(self) -> float:
        grant = self.coordinator.get_device_grant(self._key)
        if grant is None or not grant.granted:
            return 0.0
        return float(grant.reserved_w)


class RuntimeTodaySensor(_DeviceSensor):
    _attr_icon = "mdi:clock-outline"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: HousemindCoordinator, key: str) -> None:
        super().__init__(coordinator, key, "runtime_today")

    @property
    def native_value(self) -> float:
        state = self.coordinator.get_device_state(self._key)
        if state is None:
            return 0.0
        return round(float(state.runtime_24h_s), 1)


class DeviceDecisionSensor(_DeviceSensor):
    _attr_icon = "mdi:head-cog-outline"
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator: HousemindCoordinator, key: str) -> None:
        super().__init__(coordinator, key, "decision")

    @property
    def options(self) -> list[str]:
        return [reason.value for reason in Reason]

    @property
    def native_value(self) -> str | None:
        grant = self.coordinator.get_device_grant(self._key)
        if grant is None:
            return None
        return grant.reason.value
