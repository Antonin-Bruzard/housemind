"""Pure rules for the devices module (no Home Assistant, no clock)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .. import contract, validation
from .models import (
    MAX_RUNTIME_SEGMENTS,
    RUNTIME_WINDOW_S,
    Action,
    DeviceConfig,
    DeviceState,
    Override,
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

    Manual force (on/off) wins over the manual grace, as in EP. A fail-safe
    stop (``SENSORS_UNAVAILABLE``) also cuts during a grace unless the device
    is explicitly forced on. After a command, the settle window keeps the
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

    fail_safe_stop = grant.reason is contract.Reason.SENSORS_UNAVAILABLE and not grant.granted
    if state.override is Override.ON:
        target_on = True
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


def _close_open_segment(segments: list[RuntimeSegment], now: datetime) -> None:
    if segments and segments[-1].end is None:
        segments[-1] = RuntimeSegment(segments[-1].start, now)


def _compact_segments(segments: list[RuntimeSegment]) -> list[RuntimeSegment]:
    """Compact the oldest closed segments into one bounded aggregate.

    The aggregate keeps the exact summed runtime and ends at the latest end of
    the compacted prefix, so the right-packed interval never undercounts the
    recent 24-hour total and stays disjoint from the kept tail.
    """
    tail_count = MAX_RUNTIME_SEGMENTS - 1
    prefix = segments[: len(segments) - tail_count]
    tail = segments[len(segments) - tail_count :]
    total_seconds = 0.0
    for segment in prefix:
        end = segment.end if segment.end is not None else segment.start
        total_seconds += (end - segment.start).total_seconds()
    last_end = prefix[-1].end if prefix[-1].end is not None else prefix[-1].start
    merged = RuntimeSegment(
        last_end - timedelta(seconds=total_seconds),
        last_end,
    )
    return [merged, *tail]


def update_runtime(
    state: DeviceState,
    observed_on: bool,
    now: datetime,
) -> DeviceState:
    """Update the bounded 24-hour sliding runtime counter from the observed state."""
    _validate_state(state)
    if not isinstance(observed_on, bool):
        raise validation.ValidationError("observed_on must be a boolean")
    current = validation.validate_timestamp(now, name="now")

    segments = list(state.runtime_segments)
    is_on = state.is_on
    last_change_at = state.last_change_at

    if last_change_at is None:
        is_on = observed_on
        last_change_at = current
        if observed_on:
            segments.append(RuntimeSegment(current))
    elif observed_on != is_on:
        if is_on:
            _close_open_segment(segments, current)
        if observed_on:
            segments.append(RuntimeSegment(current))
        is_on = observed_on
        last_change_at = current

    floor = current - timedelta(seconds=RUNTIME_WINDOW_S)
    kept: list[RuntimeSegment] = []
    for segment in segments:
        if segment.end is not None and segment.end <= floor:
            continue
        kept.append(segment)
    if len(kept) > MAX_RUNTIME_SEGMENTS:
        kept = _compact_segments(kept)

    runtime = 0.0
    for segment in kept:
        start = segment.start
        end = segment.end if segment.end is not None else current
        effective_start = max(start, floor)
        effective_end = min(end, current)
        if effective_end > effective_start:
            runtime += (effective_end - effective_start).total_seconds()
    runtime = min(runtime, float(RUNTIME_WINDOW_S))

    return replace(
        state,
        is_on=is_on,
        last_change_at=last_change_at,
        runtime_24h_s=runtime,
        runtime_segments=tuple(kept),
    )
