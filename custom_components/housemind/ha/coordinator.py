"""Scheduled House Mind coordinator (A11, A19, A20, A35)."""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from ..const import DOMAIN
from ..core.allocator import Arbiter
from ..core.budget import MAX_TOTAL_POWER_W, Budget, EnergyReadings, compute_budget
from ..core.contract import ConsumerModule, Flexibility, Grant
from ..core.validation import validate_number
from ..modules.devices.adapters.config import serialize_device
from ..modules.devices.adapters.module import DevicesModule
from .energy import EnergySettings, EnergySnapshot, read_energy_snapshot
from .storage import HousemindStorage

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL_S = 10.0
SIGNAL_DEVICES_CHANGED = f"{DOMAIN}_devices_changed"


@dataclass(frozen=True, slots=True)
class CycleResult:
    """Everything the entities need from one coordinator cycle."""

    budget: Budget
    readings: EnergyReadings
    plan: dict[str, Any]
    granted_count: int


class HousemindCoordinator(DataUpdateCoordinator[CycleResult]):
    """Read energy sensors, compute the budget, run the arbiter and publish."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry[Any],
        storage: HousemindStorage,
        arbiter: Arbiter,
        modules: list[ConsumerModule],
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=UPDATE_INTERVAL_S),
        )
        self.storage = storage
        self.arbiter = arbiter
        self.modules = modules
        self.energy_settings = EnergySettings.from_dict(self.storage.config.get("energy"))
        self.storage.config["energy"] = self.energy_settings.to_dict()
        self._devices_module: DevicesModule | None = next(
            (module for module in modules if isinstance(module, DevicesModule)),
            None,
        )

    async def _async_update_data(self) -> CycleResult:
        now = dt_util.utcnow()
        snapshot = read_energy_snapshot(self.hass, self.energy_settings, now)

        for module in self.modules:
            prepare = getattr(module, "prepare", None)
            if prepare is None:
                continue
            try:
                result = prepare(now)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                _LOGGER.exception("Module %s failed to prepare", module.module_id)

        active_power_w = 0.0
        for module in self.modules:
            hook = getattr(module, "active_power_w", None)
            if hook is None:
                continue
            try:
                value = hook(now)
                if inspect.isawaitable(value):
                    value = await value
                active_power_w += validate_number(
                    value,
                    minimum=0.0,
                    maximum=MAX_TOTAL_POWER_W,
                    name="active_power_w",
                )
            except Exception:
                _LOGGER.exception("Module %s failed to report active power", module.module_id)

        budget = compute_budget(self.energy_settings.config, snapshot.readings, active_power_w, now)
        grants = self.arbiter.run_cycle(self.modules, now, budget)
        plan, granted_count = self._build_plan(budget, snapshot, grants)
        return CycleResult(
            budget=budget,
            readings=snapshot.readings,
            plan=plan,
            granted_count=granted_count,
        )

    def _build_plan(
        self,
        budget: Budget,
        snapshot: EnergySnapshot,
        grants: dict[str, list[Grant]],
    ) -> tuple[dict[str, Any], int]:
        metadata: dict[str, dict[str, dict[str, object]]] = {}
        for module in self.modules:
            getter = getattr(module, "plan_metadata", None)
            if getter is None:
                continue
            try:
                data = getter()
            except Exception:
                _LOGGER.exception("Module %s failed to report metadata", module.module_id)
                continue
            if isinstance(data, dict):
                metadata[module.module_id] = data

        raw_consumers: list[dict[str, Any]] = []
        for module in self.modules:
            module_grants = grants.get(module.module_id, [])
            module_meta = metadata.get(module.module_id, {})
            for grant in module_grants:
                meta = module_meta.get(grant.key, {})
                name_value = meta.get("name", grant.key)
                name = str(name_value) if isinstance(name_value, str) else grant.key
                priority_value = meta.get("priority", 50)
                priority = priority_value if isinstance(priority_value, int) else 50
                flexibility_value = meta.get("flexibility", Flexibility.PREEMPTIBLE.value)
                flexibility = (
                    flexibility_value
                    if isinstance(flexibility_value, str)
                    and flexibility_value in {item.value for item in Flexibility}
                    else Flexibility.PREEMPTIBLE.value
                )
                power_value = meta.get("power_w", 0.0)
                if isinstance(power_value, bool) or not isinstance(power_value, (int, float)):
                    power_w = 0.0
                else:
                    power_w = round(float(power_value), 1)
                raw_consumers.append(
                    {
                        "module": module.module_id,
                        "key": grant.key,
                        "name": name,
                        "priority": priority,
                        "flexibility": flexibility,
                        "power_w": power_w,
                        "granted": bool(grant.granted),
                        "reason": grant.reason.value,
                        "reserved_w": round(float(grant.reserved_w), 1) if grant.granted else 0.0,
                        "preempted_ref": grant.preempted_by,
                    }
                )

        ref_to_name = {
            f"{consumer['module']}:{consumer['key']}": consumer["name"]
            for consumer in raw_consumers
        }
        consumers: list[dict[str, Any]] = []
        for consumer in raw_consumers:
            preempted_ref = consumer["preempted_ref"]
            preempted_by: str | None = None
            if isinstance(preempted_ref, str) and preempted_ref:
                preempted_by = ref_to_name.get(preempted_ref)
            consumers.append(
                {
                    "module": consumer["module"],
                    "key": consumer["key"],
                    "name": consumer["name"],
                    "priority": consumer["priority"],
                    "flexibility": consumer["flexibility"],
                    "power_w": consumer["power_w"],
                    "granted": consumer["granted"],
                    "reason": consumer["reason"],
                    "reserved_w": consumer["reserved_w"],
                    "preempted_by": preempted_by,
                }
            )
        consumers.sort(key=lambda item: (item["priority"], item["module"], item["key"]))
        granted_count = sum(1 for consumer in consumers if consumer["granted"])
        granted_w = round(
            sum(float(consumer["reserved_w"]) for consumer in consumers if consumer["granted"]),
            1,
        )
        plan: dict[str, Any] = {
            "consumers": consumers,
            "available_w": round(float(budget.available_w), 1),
            "granted_w": granted_w,
            "budget_valid": bool(budget.valid),
            "budget_reason": None if budget.valid else budget.reason.value,
            "sources": dict(snapshot.sources),
            "unavailable_sources": list(snapshot.unavailable_sources),
            "safety_stop_after_s": self.energy_settings.config.max_age_s,
        }
        return plan, granted_count

    @property
    def plan_attributes(self) -> dict[str, Any]:
        if self.data is None:
            return {}
        return self.data.plan

    @property
    def granted_count(self) -> int:
        if self.data is None:
            return 0
        return self.data.granted_count

    @property
    def devices_module(self) -> DevicesModule | None:
        return self._devices_module

    def device_keys(self) -> list[str]:
        module = self._devices_module
        return module.device_keys() if module is not None else []

    def get_device_settings(self, key: str) -> Any:
        module = self._devices_module
        return module.get_settings(key) if module is not None else None

    def get_device_state(self, key: str) -> Any:
        module = self._devices_module
        return module.get_state(key) if module is not None else None

    def get_device_grant(self, key: str) -> Grant | None:
        module = self._devices_module
        return module.get_grant(key) if module is not None else None

    async def async_update_energy(self, changes: dict[str, Any]) -> EnergySettings:
        """Merge validated energy changes, persist and refresh immediately."""
        merged = self.energy_settings.to_dict()
        merged.update(changes)
        settings = EnergySettings.from_dict(merged)
        self.energy_settings = settings
        self.storage.config["energy"] = settings.to_dict()
        self.storage.async_delay_save_config()
        await self.async_refresh()
        return settings

    async def async_add_device(self, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        module = self._require_devices()
        settings = module.add_device(key, payload)
        async_dispatcher_send(self.hass, SIGNAL_DEVICES_CHANGED)
        await self.async_refresh()
        return {"key": key, **serialize_device(settings)}

    async def async_update_device(self, key: str, changes: dict[str, Any]) -> dict[str, Any]:
        module = self._require_devices()
        if module.get_settings(key) is None:
            raise KeyError(key)
        settings = module.update_device(key, changes)
        device_registry = dr.async_get(self.hass)
        device_entry = device_registry.async_get_device(identifiers={(DOMAIN, key)})
        if device_entry is not None:
            device_registry.async_update_device(device_entry.id, name=settings.name)
        async_dispatcher_send(self.hass, SIGNAL_DEVICES_CHANGED)
        await self.async_refresh()
        return {"key": key, **serialize_device(settings)}

    async def async_remove_device(self, key: str) -> None:
        module = self._require_devices()
        if module.get_settings(key) is None:
            raise KeyError(key)
        module.remove_device(key)
        async_dispatcher_send(self.hass, SIGNAL_DEVICES_CHANGED)
        await self.async_refresh()

    async def async_set_override(self, key: str, option: str) -> None:
        module = self._require_devices()
        if module.get_settings(key) is None:
            raise KeyError(key)
        module.set_override(key, option)
        await self.async_refresh()

    def _require_devices(self) -> DevicesModule:
        if self._devices_module is None:
            raise RuntimeError("devices module is not registered")
        return self._devices_module
