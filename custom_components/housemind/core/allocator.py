"""Full energy arbiter: ordering, hysteresis, durations, preemption and safeguards."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from .budget import MAX_TOTAL_POWER_W, Budget
from .contract import ConsumerModule, Demand, Flexibility, Grant, Reason, preempted_by_ref
from .validation import (
    MAX_POWER_W,
    ValidationError,
    is_stale,
    validate_bool,
    validate_demand,
    validate_number,
    validate_timestamp,
)

_LOGGER = logging.getLogger(__name__)

STALE_FACTOR = 3.0
MAX_INTERVAL_S = 3600.0
_EPSILON = 1e-9

_ID = tuple[str, str]


@dataclass
class _ConsumerState:
    granted: bool = False
    granted_since: datetime | None = None
    stopped_since: datetime | None = None
    active_since: datetime | None = None
    was_active: bool = False
    min_off_s: int = 0


def _validate_budget(budget: Budget) -> None:
    if not isinstance(budget, Budget):
        raise ValidationError("budget must be a Budget")
    validate_number(
        budget.available_w,
        minimum=-MAX_TOTAL_POWER_W,
        maximum=MAX_TOTAL_POWER_W,
        name="available_w",
    )
    validate_number(budget.base_load_w, minimum=0.0, maximum=MAX_TOTAL_POWER_W, name="base_load_w")
    validate_number(
        budget.grid_import_w,
        minimum=-MAX_TOTAL_POWER_W,
        maximum=MAX_TOTAL_POWER_W,
        name="grid_import_w",
    )
    validate_number(budget.solar_w, minimum=0.0, maximum=MAX_TOTAL_POWER_W, name="solar_w")
    validate_number(
        budget.battery_discharge_w,
        minimum=0.0,
        maximum=MAX_TOTAL_POWER_W,
        name="battery_discharge_w",
    )
    if budget.grid_max_w is not None:
        validate_number(budget.grid_max_w, minimum=0.0, maximum=MAX_POWER_W, name="grid_max_w")
    validate_bool(budget.valid, name="valid")
    validate_bool(budget.fail_safe, name="fail_safe")
    if not isinstance(budget.reason, Reason):
        raise ValidationError("reason must be a Reason value")


class Arbiter:
    """Collects demands from registered modules and allocates power grants."""

    def __init__(self) -> None:
        self._last_demands: dict[str, list[Demand]] = {}
        self._states: dict[_ID, _ConsumerState] = {}
        self._initialized = False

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
        budget: Budget | None = None,
    ) -> dict[str, list[Grant]]:
        """Run one cycle and return the grants sent to each module."""
        current = validate_timestamp(now, name="now")
        effective_budget = (
            budget
            if budget is not None
            else Budget(
                available_w=0.0,
                base_load_w=0.0,
                valid=True,
                reason=Reason.OK,
            )
        )
        _validate_budget(effective_budget)
        first_cycle = not self._initialized

        collected: list[tuple[ConsumerModule, list[Demand | Grant], float | None]] = []
        for module in modules:
            module_id = module.module_id
            entries = self._collect(module, current)
            try:
                max_age: float | None = self.max_age_s(module)
            except Exception:
                _LOGGER.exception("Module %s has an invalid interval_s", module_id)
                max_age = None
            collected.append((module, entries, max_age))

        decisions: dict[_ID, Grant] = {}
        candidates: list[Demand] = []
        active_demands: list[Demand] = []
        holds: set[_ID] = set()
        active_since_map: dict[_ID, datetime] = {}

        for _module, entries, max_age in collected:
            for entry in entries:
                if isinstance(entry, Grant):
                    decisions[(_module.module_id, entry.key)] = entry
                    continue
                ident = (entry.module, entry.key)
                state = self._states.setdefault(ident, _ConsumerState())
                state.min_off_s = entry.min_off_s
                if max_age is None:
                    decisions[ident] = Grant(entry.key, False, Reason.INVALID_DEMAND)
                    continue
                if is_stale(entry.declared_at, current, max_age_s=max_age):
                    decisions[ident] = Grant(entry.key, False, Reason.STALE_DEMAND)
                    continue
                if entry.active:
                    active_demands.append(entry)
                    if first_cycle and not state.was_active:
                        active_since_map[ident] = current - timedelta(seconds=entry.min_on_s)
                    elif not state.was_active or state.active_since is None:
                        active_since_map[ident] = current
                    else:
                        active_since_map[ident] = state.active_since
                hold = (
                    not entry.wants_power
                    and state.granted
                    and entry.flexibility is not Flexibility.FORCED
                    and self._within_min_on(state, entry, current)
                )
                if not entry.wants_power and not hold:
                    decisions[ident] = Grant(entry.key, False, Reason.NO_DEMAND)
                    continue
                if hold:
                    holds.add(ident)
                candidates.append(entry)

        if not effective_budget.valid:
            self._decide_invalid_budget(decisions, candidates, holds, effective_budget)
        else:
            self._decide_valid_budget(
                decisions,
                candidates,
                active_demands,
                active_since_map,
                effective_budget,
                current,
                first_cycle,
            )

        results: dict[str, list[Grant]] = {}
        seen: set[_ID] = set()
        for module, entries, _max_age in collected:
            module_id = module.module_id
            grants: list[Grant] = []
            for entry in entries:
                key = entry.key
                ident = (module_id, key)
                seen.add(ident)
                if isinstance(entry, Grant):
                    grants.append(entry)
                    self._update_state(
                        self._states.setdefault(ident, _ConsumerState()),
                        entry,
                        active=False,
                        demand=None,
                        current=current,
                        first_cycle=first_cycle,
                    )
                    continue
                grant = decisions[ident]
                grants.append(grant)
                self._update_state(
                    self._states.setdefault(ident, _ConsumerState()),
                    grant,
                    active=entry.active,
                    demand=entry,
                    current=current,
                    first_cycle=first_cycle,
                )
            results[module_id] = grants

        for ident in list(self._states):
            if ident in seen:
                continue
            state = self._states[ident]
            if state.granted:
                state.stopped_since = current
            state.granted = False
            state.granted_since = None
            state.was_active = False
            state.active_since = None
            if (
                state.stopped_since is None
                or (current - state.stopped_since).total_seconds() >= state.min_off_s
            ):
                del self._states[ident]

        registered_ids = {module.module_id for module, _entries, _max_age in collected}
        for module_id in list(self._last_demands):
            if module_id not in registered_ids:
                del self._last_demands[module_id]

        for module, _entries, _max_age in collected:
            self._apply(module, results[module.module_id], current)

        if effective_budget.valid:
            self._initialized = True
        return results

    def _decide_invalid_budget(
        self,
        decisions: dict[_ID, Grant],
        candidates: list[Demand],
        holds: set[_ID],
        budget: Budget,
    ) -> None:
        forced = sorted(
            (d for d in candidates if d.flexibility is Flexibility.FORCED),
            key=lambda d: (d.priority, d.module, d.key),
        )
        used = 0.0
        for demand in forced:
            ident = (demand.module, demand.key)
            if self._invalid_grid_exceeded(budget, used + demand.power_w):
                decisions[ident] = Grant(demand.key, False, Reason.GRID_LIMIT)
                continue
            decisions[ident] = Grant(demand.key, True, Reason.OK, demand.power_w)
            used += demand.power_w
        for demand in candidates:
            if demand.flexibility is Flexibility.FORCED:
                continue
            ident = (demand.module, demand.key)
            state = self._states[ident]
            if budget.fail_safe:
                decisions[ident] = Grant(demand.key, False, Reason.SENSORS_UNAVAILABLE)
            elif state.granted or demand.active or ident in holds:
                decisions[ident] = Grant(
                    demand.key, True, Reason.SENSORS_UNAVAILABLE, demand.power_w
                )
            else:
                decisions[ident] = Grant(demand.key, False, Reason.SENSORS_UNAVAILABLE)

    def _decide_valid_budget(
        self,
        decisions: dict[_ID, Grant],
        candidates: list[Demand],
        active_demands: list[Demand],
        active_since_map: dict[_ID, datetime],
        budget: Budget,
        now: datetime,
        first_cycle: bool,
    ) -> None:
        active_total = sum(d.power_w for d in active_demands)
        used = active_total
        reserved_nonactive = 0.0
        active_granted_total = 0.0
        tentative: set[_ID] = set()
        for demand in candidates:
            ident = (demand.module, demand.key)
            state = self._states[ident]
            if not first_cycle and not demand.active and state.granted:
                tentative.add(ident)
                used += demand.power_w
                reserved_nonactive += demand.power_w

        def add_nonactive(demand: Demand) -> None:
            nonlocal used, reserved_nonactive
            ident = (demand.module, demand.key)
            if ident in tentative:
                tentative.remove(ident)
                return
            used += demand.power_w
            reserved_nonactive += demand.power_w

        def drop_nonactive(demand: Demand) -> None:
            nonlocal used, reserved_nonactive
            ident = (demand.module, demand.key)
            if ident in tentative:
                tentative.remove(ident)
                used -= demand.power_w
                reserved_nonactive -= demand.power_w

        forced_candidates = sorted(
            (d for d in candidates if d.flexibility is Flexibility.FORCED),
            key=lambda d: (d.priority, d.module, d.key),
        )
        for demand in forced_candidates:
            ident = (demand.module, demand.key)
            if demand.active:
                projected = used
            else:
                projected = used if ident in tentative else used + demand.power_w
            if self._grid_exceeded(budget, projected):
                decisions[ident] = Grant(demand.key, False, Reason.GRID_LIMIT)
                if not demand.active:
                    drop_nonactive(demand)
                continue
            decisions[ident] = Grant(demand.key, True, Reason.OK, demand.power_w)
            if demand.active:
                active_granted_total += demand.power_w
            else:
                add_nonactive(demand)

        others = [d for d in candidates if d.flexibility is not Flexibility.FORCED]
        others.sort(
            key=lambda d: (
                d.priority,
                0 if (self._states[(d.module, d.key)].granted or d.active) else 1,
                d.module,
                d.key,
            )
        )
        preempted: dict[_ID, str] = {}
        first_cycle_new_used = False

        for demand in others:
            ident = (demand.module, demand.key)
            if ident in preempted:
                decisions[ident] = Grant(demand.key, False, Reason.PREEMPTED, 0.0, preempted[ident])
                continue
            state = self._states[ident]
            prev_granted = state.granted
            tolerance = demand.hysteresis_w if prev_granted else 0.0
            if demand.flexibility is not Flexibility.FORCED and self._within_min_on(
                state, demand, now
            ):
                decisions[ident] = Grant(demand.key, True, Reason.MIN_ON, demand.power_w)
                if demand.active:
                    active_granted_total += demand.power_w
                else:
                    add_nonactive(demand)
                continue

            if first_cycle and demand.active:
                decisions[ident] = Grant(demand.key, True, Reason.OK, demand.power_w)
                active_granted_total += demand.power_w
                continue

            if not prev_granted and not demand.active and state.stopped_since is not None:
                elapsed_off = (now - state.stopped_since).total_seconds()
                if elapsed_off < demand.min_off_s:
                    decisions[ident] = Grant(demand.key, False, Reason.MIN_OFF)
                    continue

            new_turn_on_first_cycle = first_cycle and not demand.active
            if new_turn_on_first_cycle:
                if demand.flexibility is not Flexibility.PREEMPTIBLE:
                    decisions[ident] = Grant(demand.key, False, Reason.INSUFFICIENT_POWER)
                    continue
                if first_cycle_new_used:
                    decisions[ident] = Grant(demand.key, False, Reason.INSUFFICIENT_POWER)
                    continue

            counted_nonactive = ident in tentative
            if demand.active:
                required = active_granted_total + reserved_nonactive + demand.power_w
                limit = budget.available_w + tolerance
                fits = required <= limit + _EPSILON
            else:
                required = used + (0.0 if counted_nonactive else demand.power_w)
                limit = budget.available_w + tolerance
                fits = required <= limit + _EPSILON

            if fits:
                decisions[ident] = Grant(demand.key, True, Reason.OK, demand.power_w)
                if demand.active:
                    active_granted_total += demand.power_w
                else:
                    add_nonactive(demand)
                if new_turn_on_first_cycle:
                    first_cycle_new_used = True
                continue

            if first_cycle:
                decisions[ident] = Grant(demand.key, False, Reason.INSUFFICIENT_POWER)
                drop_nonactive(demand)
                continue

            if demand.active:
                deficit = (active_granted_total + reserved_nonactive + demand.power_w) - limit
            else:
                deficit = used + (0.0 if counted_nonactive else demand.power_w) - limit

            targets: list[tuple[Demand, float]] = []
            for candidate in others:
                target_id = (candidate.module, candidate.key)
                if target_id == ident or target_id in preempted:
                    continue
                if candidate.priority <= demand.priority:
                    continue
                if candidate.flexibility is not Flexibility.PREEMPTIBLE:
                    continue
                target_state = self._states[target_id]
                if not (target_state.granted or candidate.active):
                    continue
                on_since = self._on_since(candidate, target_state, active_since_map)
                if on_since is not None and ((now - on_since).total_seconds() < candidate.min_on_s):
                    continue
                if candidate.active:
                    freeable = 0.0 if demand.active else candidate.power_w
                else:
                    freeable = candidate.power_w
                if freeable <= 0.0:
                    continue
                targets.append((candidate, freeable))

            if not targets:
                decisions[ident] = Grant(demand.key, False, Reason.INSUFFICIENT_POWER)
                drop_nonactive(demand)
                continue

            targets.sort(key=lambda item: (-item[0].priority, item[0].module, item[0].key))
            selected: list[tuple[Demand, float]] = []
            freed = 0.0
            for item in targets:
                selected.append(item)
                freed += item[1]
                if freed >= deficit - _EPSILON:
                    break
            if freed < deficit - _EPSILON:
                decisions[ident] = Grant(demand.key, False, Reason.INSUFFICIENT_POWER)
                drop_nonactive(demand)
                continue

            for item in sorted(
                selected, key=lambda entry: (entry[0].priority, entry[0].module, entry[0].key)
            ):
                target, freeable = item
                if freed - freeable >= deficit - _EPSILON:
                    selected.remove(item)
                    freed -= freeable

            requester_ref = preempted_by_ref(demand.module, demand.key)
            for target, _freeable in selected:
                target_id = (target.module, target.key)
                preempted[target_id] = requester_ref
                decisions[target_id] = Grant(
                    target.key, False, Reason.PREEMPTED, 0.0, requester_ref
                )
                if target.active:
                    used -= target.power_w
                elif target_id in tentative:
                    tentative.remove(target_id)
                    used -= target.power_w
                    reserved_nonactive -= target.power_w

            decisions[ident] = Grant(demand.key, True, Reason.OK, demand.power_w)
            if demand.active:
                active_granted_total += demand.power_w
            else:
                add_nonactive(demand)

    def _invalid_grid_exceeded(self, budget: Budget, projected_used: float) -> bool:
        if budget.grid_max_w is None:
            return False
        estimate = max(0.0, budget.base_load_w + projected_used)
        return estimate > budget.grid_max_w + _EPSILON

    def _grid_exceeded(self, budget: Budget, projected_used: float) -> bool:
        if budget.grid_max_w is None:
            return False
        estimate = max(0.0, budget.base_load_w + projected_used - budget.solar_w)
        return estimate > budget.grid_max_w + _EPSILON

    def _within_min_on(self, state: _ConsumerState, demand: Demand, now: datetime) -> bool:
        if not state.granted or state.granted_since is None:
            return False
        elapsed = (now - state.granted_since).total_seconds()
        return elapsed < demand.min_on_s

    def _on_since(
        self,
        demand: Demand,
        state: _ConsumerState,
        active_since_map: dict[_ID, datetime],
    ) -> datetime | None:
        if state.granted:
            return state.granted_since
        return active_since_map.get((demand.module, demand.key))

    def _update_state(
        self,
        state: _ConsumerState,
        grant: Grant,
        *,
        active: bool,
        demand: Demand | None,
        current: datetime,
        first_cycle: bool,
    ) -> None:
        if grant.granted:
            if not state.granted or state.granted_since is None:
                if first_cycle and active and demand is not None:
                    state.granted_since = current - timedelta(seconds=demand.min_on_s)
                else:
                    state.granted_since = current
            state.granted = True
            state.stopped_since = None
        else:
            if state.granted:
                state.stopped_since = current
            state.granted = False
            state.granted_since = None
        if demand is not None and active:
            if not state.was_active or state.active_since is None:
                if first_cycle and not state.was_active:
                    state.active_since = current - timedelta(seconds=demand.min_on_s)
                else:
                    state.active_since = current
            state.was_active = True
        else:
            state.was_active = False
            state.active_since = None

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
                if isinstance(demand, Demand) and isinstance(demand.key, str) and demand.key.strip()
                else None
            )
            if key is None:
                _LOGGER.debug(
                    "Ignoring demand without a usable key from module %s", module.module_id
                )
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

    def _apply(self, module: ConsumerModule, grants: list[Grant], now: datetime) -> None:
        try:
            module.apply(grants, now)
        except Exception:
            _LOGGER.exception("Module %s failed to apply grants", module.module_id)
