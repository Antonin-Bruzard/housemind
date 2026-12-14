"""Minimal arbiter cycle for the lot 0 skeleton."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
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

ARBITER_INTERVAL_S = 10.0
STALE_FACTOR = 3.0
MAX_INTERVAL_S = 3600.0


class Arbiter:
    """Collects demands from registered modules and returns grants per consumer."""

    def __init__(
        self,
        *,
        interval_s: float = ARBITER_INTERVAL_S,
        module_intervals_s: Mapping[str, float] | None = None,
    ) -> None:
        self._interval_s = validate_number(
            interval_s, minimum=0.0, maximum=MAX_INTERVAL_S, name="interval_s"
        )
        self._module_intervals_s = {
            module_id: validate_number(
                interval, minimum=0.0, maximum=MAX_INTERVAL_S, name="module interval"
            )
            for module_id, interval in (module_intervals_s or {}).items()
        }
        self._last_demands: dict[str, list[Demand]] = {}

    def max_age_s(self, module_id: str) -> float:
        """Maximum accepted demand age for a module."""
        interval = self._module_intervals_s.get(module_id, self._interval_s)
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
            demands = self._collect(module, current)
            grants = self._decide(module_id, demands, current)
            results[module_id] = grants
            self._apply(module, grants, current)
        return results

    def _collect(self, module: ConsumerModule, now: datetime) -> list[Demand]:
        try:
            raw_demands = list(module.declare(now))
        except Exception:
            _LOGGER.exception("Module %s failed to declare demands", module.module_id)
            return [
                replace(demand, wants_power=False, active=False, declared_at=now)
                for demand in self._last_demands.get(module.module_id, [])
            ]

        valid: list[Demand] = []
        seen: set[str] = set()
        for demand in raw_demands:
            try:
                checked = validate_demand(demand)
            except ValidationError:
                _LOGGER.debug("Ignoring invalid demand from module %s", module.module_id)
                continue
            if checked.module != module.module_id:
                _LOGGER.debug("Ignoring demand with mismatched module id")
                continue
            if checked.key in seen:
                _LOGGER.debug("Ignoring duplicate demand key from module %s", module.module_id)
                continue
            seen.add(checked.key)
            valid.append(checked)
        self._last_demands[module.module_id] = valid
        return valid

    def _decide(self, module_id: str, demands: Sequence[Demand], now: datetime) -> list[Grant]:
        max_age = self.max_age_s(module_id)
        grants: list[Grant] = []
        for demand in demands:
            if is_stale(demand.declared_at, now, max_age_s=max_age):
                grants.append(Grant(demand.key, False, Reason.STALE_DEMAND, 0.0, ""))
            elif not demand.wants_power:
                grants.append(Grant(demand.key, False, Reason.NO_DEMAND, 0.0, ""))
            else:
                grants.append(Grant(demand.key, False, Reason.INSUFFICIENT_POWER, 0.0, ""))
        return grants

    def _apply(self, module: ConsumerModule, grants: list[Grant], now: datetime) -> None:
        try:
            module.apply(grants, now)
        except Exception:
            _LOGGER.exception("Module %s failed to apply grants", module.module_id)
