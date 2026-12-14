"""Pure rules for the devices module (no Home Assistant, no clock)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .. import contract, validation
from .models import (
    MAX_RUNTIME_BUCKETS,
    RUNTIME_WINDOW_S,
    Action,
    DeviceConfig,
    DeviceState,
    Override,
    RuntimeBucket,
    RuntimeSegment,
)

#: Module identifier used in every Demand declared by the devices module.
MODULE_ID = "devices"
#: Delay accepted for our own switch command to appear in the observed state (EP parity).
COMMAND_SETTLE_S = 30.0
#: Extra slack on top of the command settle delay (EP parity).
COMMAND_SETTLE_SLACK_S = 5.0


def _validate_config(config: DeviceConfig) -> None:
    if not isinstance(config, DeviceConfig):
        raise validation.ValidationError("config must be a DeviceConfig")


def _validate_state(state: DeviceState) -> None:
    if not isinstance(state, DeviceState):
        raise validation.ValidationError("state must be a DeviceState")


def _in_grace(state: DeviceState, now: datetime) -> bool:
    return state.manual_grace_until is not None and now < state.manual_grace_until


def deficit_s(config: DeviceConfig, state: DeviceState) -> float:
    """Remaining runtime needed to reach the 24-hour minimum quota."""
    _validate_config(config)
    _validate_state(state)
    if config.min_runtime_24h_s <= 0:
        return 0.0
    return max(0.0, float(config.min_runtime_24h_s) - state.runtime_24h_s)


def build_demand(
    config: DeviceConfig,
    state: DeviceState,
    offpeak_active: bool,
    now: datetime,
) -> contract.Demand:
    """Translate one device into a Demand for the arbiter."""
    _validate_config(config)
    _validate_state(state)
    if not isinstance(offpeak_active, bool):
        raise validation.ValidationError("offpeak_active must be a boolean")
    current = validation.validate_timestamp(now, name="now")

    if state.override is Override.ON:
        flexibility = contract.Flexibility.FORCED
        wants_power = True
    elif state.override is Override.OFF:
        flexibility = contract.Flexibility.FORCED
        wants_power = False
    elif _in_grace(state, current):
        flexibility = contract.Flexibility.PROTECTED
        wants_power = state.is_on
    else:
        if offpeak_active and config.hc_fallback and deficit_s(config, state) > 0:
            flexibility = contract.Flexibility.FORCED
        else:
            flexibility = config.base_flexibility
        wants_power = True

    power_w = config.power_w
    if state.is_on and state.measured_power_w is not None:
        power_w = state.measured_power_w

    return contract.Demand(
        key=config.key,
        module=MODULE_ID,
        priority=config.priority,
        power_w=power_w,
        wants_power=wants_power,
        active=state.is_on,
        flexibility=flexibility,
        min_on_s=config.min_on_s,
        min_off_s=config.min_off_s,
        hysteresis_w=config.hysteresis_w,
        declared_at=current,
    )


def _recent_command(state: DeviceState, now: datetime) -> bool:
    if state.last_command_at is None:
        return False
    elapsed = (now - state.last_command_at).total_seconds()
    return 0.0 <= elapsed < COMMAND_SETTLE_S


def decide_action(
    config: DeviceConfig,
    state: DeviceState,
    grant: contract.Grant,
    now: datetime,
) -> Action:
    """Turn a grant into an action.

    Manual force (on/off) wins over the manual grace, as in EP, except that
    ``grid_limit`` prevails over a manual force on (A19). A fail-safe stop
    (``SENSORS_UNAVAILABLE``) also cuts during a grace unless the device is
    explicitly forced on. After a command, the settle window keeps the
    decision at ``NONE`` until the observed state catches up, and the same
    command is never resent on every cycle.
    """
    _validate_config(config)
    _validate_state(state)
    if not isinstance(grant, contract.Grant):
        raise validation.ValidationError("grant must be a Grant")
    if not isinstance(grant.granted, bool):
        raise validation.ValidationError("grant.granted must be a boolean")
    if grant.key != config.key:
        raise validation.ValidationError("grant key does not match config key")
    current = validation.validate_timestamp(now, name="now")

    # Decided EP deviation (A46): the fail-safe stop cuts through a manual
    # grace (EP scheduler.py:242 runs before the forcing step) but never
    # overrides an explicit manual force on.
    fail_safe_stop = grant.reason is contract.Reason.SENSORS_UNAVAILABLE and not grant.granted
    if state.override is Override.ON:
        target_on = grant.granted or grant.reason is not contract.Reason.GRID_LIMIT
    elif state.override is Override.OFF:
        target_on = False
    else:
        if _in_grace(state, current) and not fail_safe_stop:
            return Action.NONE
        target_on = grant.granted

    if target_on == state.is_on:
        return Action.NONE
    if _recent_command(state, current):
        return Action.NONE
    return Action.TURN_ON if target_on else Action.TURN_OFF


def _matches_recent_command(state: DeviceState, now: datetime, observed_on: bool) -> bool:
    if state.last_command_at is None or state.last_commanded_on is None:
        return False
    elapsed = (now - state.last_command_at).total_seconds()
    settled = 0.0 <= elapsed <= COMMAND_SETTLE_S + COMMAND_SETTLE_SLACK_S
    return settled and state.last_commanded_on is observed_on


def detect_manual_action(
    config: DeviceConfig,
    state: DeviceState,
    observed_on: bool,
    now: datetime,
) -> DeviceState:
    """Open a manual grace period when the observed state changed uncommanded.

    Call this before ``update_runtime`` so the comparison uses the previous
    observed state; ``update_runtime`` records the new state afterwards.
    """
    _validate_config(config)
    _validate_state(state)
    if not isinstance(observed_on, bool):
        raise validation.ValidationError("observed_on must be a boolean")
    current = validation.validate_timestamp(now, name="now")

    if state.last_change_at is None or observed_on == state.is_on:
        return state
    if _matches_recent_command(state, current, observed_on):
        return state
    if config.manual_grace_s <= 0:
        return state
    return replace(
        state,
        manual_grace_until=current + timedelta(seconds=config.manual_grace_s),
    )


def _find_bucket_index(buckets: list[RuntimeBucket], minute: datetime) -> int:
    low, high = 0, len(buckets)
    while low < high:
        mid = (low + high) // 2
        if buckets[mid].minute < minute:
            low = mid + 1
        else:
            high = mid
    return low


def _add_interval_to_buckets(
    buckets: list[RuntimeBucket],
    start: datetime,
    end: datetime,
    floor_minute: datetime,
    current: datetime,
) -> list[RuntimeBucket]:
    """Fold one closed on-interval into timestamped per-minute buckets.

    The oldest bucket is kept whole even when it straddles the window floor:
    the proration happens at read time so the stored minute stays complete.
    """
    clip_start = max(start, floor_minute)
    clip_end = min(end, current)
    if clip_end <= clip_start:
        return buckets
    cursor = clip_start.replace(second=0, microsecond=0)
    while cursor < clip_end:
        minute_end = cursor + timedelta(minutes=1)
        overlap_start = max(clip_start, cursor)
        overlap_end = min(clip_end, minute_end)
        added = (overlap_end - overlap_start).total_seconds()
        if added > 0:
            index = _find_bucket_index(buckets, cursor)
            if index < len(buckets) and buckets[index].minute == cursor:
                seconds = min(60.0, buckets[index].seconds + added)
                buckets[index] = RuntimeBucket(cursor, seconds)
            else:
                buckets.insert(index, RuntimeBucket(cursor, added))
        cursor = minute_end
    return buckets


def _trim_buckets(buckets: list[RuntimeBucket], floor_minute: datetime) -> list[RuntimeBucket]:
    first = _find_bucket_index(buckets, floor_minute)
    if first:
        buckets = buckets[first:]
    if len(buckets) > MAX_RUNTIME_BUCKETS:
        buckets = buckets[-MAX_RUNTIME_BUCKETS:]
    return buckets


def _runtime_from_buckets(
    buckets: list[RuntimeBucket],
    floor: datetime,
    current: datetime,
) -> float:
    total = 0.0
    first_index = 0
    if buckets and buckets[0].minute < floor:
        oldest = buckets[0]
        minute_end = oldest.minute + timedelta(minutes=1)
        fraction = (minute_end - floor).total_seconds() / 60.0
        total += oldest.seconds * max(0.0, min(1.0, fraction))
        first_index = 1
    for bucket in buckets[first_index:]:
        if bucket.minute > current:
            break
        total += bucket.seconds
    return total


def update_runtime(
    state: DeviceState,
    observed_on: bool,
    now: datetime,
) -> DeviceState:
    """Update the bounded 24-hour sliding runtime counter from the observed state.

    Closed intervals land in timestamped per-minute buckets (at most 1 440),
    while the currently open segment stays exact; the oldest minute straddling
    the 24-hour floor is counted pro rata.
    """
    _validate_state(state)
    if not isinstance(observed_on, bool):
        raise validation.ValidationError("observed_on must be a boolean")
    current = validation.validate_timestamp(now, name="now")

    floor = current - timedelta(seconds=RUNTIME_WINDOW_S)
    floor_minute = floor.replace(second=0, microsecond=0)
    buckets = list(state.runtime_buckets)
    segments = list(state.runtime_segments)
    is_on = state.is_on
    last_change_at = state.last_change_at

    if last_change_at is None:
        is_on = observed_on
        last_change_at = current
        if observed_on:
            segments = [RuntimeSegment(current)]
        else:
            segments = []
    elif observed_on != is_on:
        if is_on and segments:
            if current > segments[-1].start:
                buckets = _add_interval_to_buckets(
                    buckets, segments[-1].start, current, floor_minute, current
                )
            segments = []
        if observed_on:
            segments = [RuntimeSegment(current)]
        is_on = observed_on
        last_change_at = current

    buckets = _trim_buckets(buckets, floor_minute)

    runtime = _runtime_from_buckets(buckets, floor, current)
    if is_on and segments:
        effective_start = max(segments[-1].start, floor)
        if current > effective_start:
            runtime += (current - effective_start).total_seconds()
    runtime = max(0.0, min(runtime, float(RUNTIME_WINDOW_S)))

    return replace(
        state,
        is_on=is_on,
        last_change_at=last_change_at,
        runtime_24h_s=runtime,
        runtime_buckets=tuple(buckets),
        runtime_segments=tuple(segments),
    )
