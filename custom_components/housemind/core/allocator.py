"""Minimal arbiter cycle for the lot 0 skeleton."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from .contract import ConsumerModule, Demand, Grant, Reason
from .validation import (
    ValidationError,
    is_stale,
    validate_demand,
    validate_number,
    validate_timestamp,
)

_LOGGER = logging.getLogger(__name__)

STALE_FACTOR = 3.0
MAX_INTERVAL_S = 3600.0


class Arbiter:
    """Collects demands from registered modules and returns grants per consumer."""

    def __init__(self) -> None:
        self._last_demands: dict[str, list[Demand]] = {}

    def max_age_s(self, module: ConsumerModule) -> float:
        """Maximum accepted demand age for a module, from its own interval."""
        interval = validate_number(
            module.interval_s, minimum=0.0, maximum=MAX_INTERVAL_S, name="interval_s"
        )
        if interval <= 0:
            raise ValidationError("interval_s must be greater than zero")
        return STALE_FACTOR * interval

    def run_cycle(
        self,
        modules: Sequence[ConsumerModule],
        now: datetime,
    ) -> dict[str, list[Grant]]:
        """Run one cycle and return the grants sent to each module."""
        current = validate_timestamp(now, name="now")
        results: dict[str, list[Grant]] = {}
        for module in modules:
            module_id = module.module_id
            entries = self._collect(module, current)
            try:
                max_age = self.max_age_s(module)
            except ValidationError:
                _LOGGER.exception("Module %s has an invalid interval_s", module_id)
                grants = [
                    Grant(entry.key, False, Reason.INVALID_DEMAND) for entry in entries
                ]
            else:
                grants = self._decide(entries, current, max_age)
            results[module_id] = grants
            self._apply(module, grants, current)
        return results

    def _collect(self, module: ConsumerModule, now: datetime) -> list[Demand | Grant]:
        try:
            raw_demands = list(module.declare(now))
        except Exception:
            _LOGGER.exception("Module %s failed to declare demands", module.module_id)
            return [
                replace(demand, wants_power=False, active=False, declared_at=now)
                for demand in self._last_demands.get(module.module_id, [])
            ]

        keyed: list[tuple[str, object]] = []
        counts: dict[str, int] = {}
        for demand in raw_demands:
            key = (
                demand.key
                if isinstance(demand, Demand)
                and isinstance(demand.key, str)
                and demand.key.strip()
                else None
            )
            if key is None:
                _LOGGER.debug("Ignoring demand without a usable key from module %s", module.module_id)
                continue
            keyed.append((key, demand))
            counts[key] = counts.get(key, 0) + 1

        entries: list[Demand | Grant] = []
        valid: list[Demand] = []
        refused_duplicates: set[str] = set()
        for key, item in keyed:
            if counts[key] > 1:
                if key not in refused_duplicates:
                    refused_duplicates.add(key)
                    _LOGGER.debug("Duplicate demand key from module %s", module.module_id)
                    entries.append(Grant(key, False, Reason.INVALID_DEMAND))
                continue
            try:
                checked = validate_demand(item)
            except ValidationError:
                _LOGGER.debug("Invalid demand from module %s", module.module_id)
                entries.append(Grant(key, False, Reason.INVALID_DEMAND))
                continue
            if checked.module != module.module_id:
                _LOGGER.debug("Demand with mismatched module id from %s", module.module_id)
                entries.append(Grant(key, False, Reason.INVALID_DEMAND))
                continue
            valid.append(checked)
            entries.append(checked)
        self._last_demands[module.module_id] = valid
        return entries

    def _decide(
        self,
        entries: Sequence[Demand | Grant],
        now: datetime,
        max_age: float,
    ) -> list[Grant]:
        grants: list[Grant] = []
        for entry in entries:
            if isinstance(entry, Grant):
                grants.append(entry)
                continue
            if is_stale(entry.declared_at, now, max_age_s=max_age):
                grants.append(Grant(entry.key, False, Reason.STALE_DEMAND))
            elif not entry.wants_power:
                grants.append(Grant(entry.key, False, Reason.NO_DEMAND))
            else:
                grants.append(Grant(entry.key, False, Reason.INSUFFICIENT_POWER))
        return grants

    def _apply(self, module: ConsumerModule, grants: list[Grant], now: datetime) -> None:
        try:
            module.apply(grants, now)
        except Exception:
            _LOGGER.exception("Module %s failed to apply grants", module.module_id)
