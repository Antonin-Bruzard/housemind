"""Sliding 24-hour runtime counter tests for the devices module (S14)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.validation import ValidationError
from custom_components.housemind.modules.devices.logic import (
    MAX_RUNTIME_BUCKETS,
    RUNTIME_WINDOW_S,
    DeviceState,
    Override,
    RuntimeBucket,
    RuntimeSegment,
    update_runtime,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def naive_runtime(events: list[tuple[datetime, bool]], now: datetime) -> float:
    """Compute the exact in-window on-time from raw observations."""
    floor = now - timedelta(seconds=RUNTIME_WINDOW_S)
    total = 0.0
    previous_time: datetime | None = None
    previous_on = False
    for timestamp, observed_on in events:
        if previous_time is not None and previous_on:
            start = max(previous_time, floor)
            end = min(timestamp, now)
            if end > start:
                total += (end - start).total_seconds()
        previous_time = timestamp
        previous_on = observed_on
    if previous_time is not None and previous_on:
        start = max(previous_time, floor)
        if now > start:
            total += (now - start).total_seconds()
    return min(total, float(RUNTIME_WINDOW_S))


def replay(
    events: list[tuple[datetime, bool]],
    *,
    state: DeviceState | None = None,
) -> DeviceState:
    current = state if state is not None else DeviceState()
    for timestamp, observed_on in events:
        current = update_runtime(current, observed_on, timestamp)
    return current


def assert_matches_truth(
    state: DeviceState,
    events: list[tuple[datetime, bool]],
    now: datetime,
) -> None:
    truth = naive_runtime(events, now)
    error = state.runtime_24h_s - truth
    assert abs(error) <= 60.0
    assert error <= 60.0
    assert len(state.runtime_buckets) <= MAX_RUNTIME_BUCKETS


def test_first_observation_off_records_change_only() -> None:
    state = update_runtime(DeviceState(), False, NOW)
    assert state.is_on is False
    assert state.last_change_at == NOW
    assert state.runtime_24h_s == 0.0
    assert state.runtime_buckets == ()
    assert state.runtime_segments == ()


def test_first_observation_on_starts_open_segment() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    assert state.is_on is True
    assert state.last_change_at == NOW
    assert state.runtime_24h_s == 0.0
    assert state.runtime_segments == (RuntimeSegment(NOW, None),)
    assert state.runtime_buckets == ()


def test_continuous_on_accumulates_at_each_cycle() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    later = NOW + timedelta(minutes=10)
    state = update_runtime(state, True, later)
    assert state.is_on is True
    assert state.last_change_at == NOW
    assert state.runtime_24h_s == 600.0
    assert state.runtime_segments == (RuntimeSegment(NOW, None),)
    assert state.runtime_buckets == ()


def test_switch_on_then_off_fills_minute_buckets() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    state = update_runtime(state, False, NOW + timedelta(minutes=10))
    assert state.is_on is False
    assert state.last_change_at == NOW + timedelta(minutes=10)
    assert state.runtime_segments == ()
    assert len(state.runtime_buckets) == 10
    assert state.runtime_buckets[0] == RuntimeBucket(NOW, 60.0)
    assert sum(bucket.seconds for bucket in state.runtime_buckets) == 600.0
    assert state.runtime_24h_s == 600.0
    later = NOW + timedelta(hours=2)
    state = update_runtime(state, False, later)
    assert state.runtime_24h_s == 600.0


def test_floating_seconds_are_summed_per_minute() -> None:
    state = update_runtime(DeviceState(), True, NOW + timedelta(seconds=10))
    state = update_runtime(state, False, NOW + timedelta(seconds=40))
    assert state.runtime_buckets == (RuntimeBucket(NOW, 30.0),)
    assert state.runtime_24h_s == 30.0


def test_second_on_period_adds_to_counter() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    state = update_runtime(state, False, NOW + timedelta(minutes=10))
    state = update_runtime(state, True, NOW + timedelta(hours=1))
    state = update_runtime(state, True, NOW + timedelta(hours=1, minutes=5))
    assert state.runtime_24h_s == 900.0
    assert len(state.runtime_buckets) == 10
    assert state.runtime_segments[-1] == RuntimeSegment(NOW + timedelta(hours=1), None)


def test_sliding_window_drops_old_buckets_and_keeps_recent() -> None:
    floor = NOW - timedelta(seconds=RUNTIME_WINDOW_S)
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=1),
        runtime_buckets=(
            RuntimeBucket(floor - timedelta(minutes=1), 60.0),
            RuntimeBucket(floor, 30.0),
            RuntimeBucket(floor + timedelta(hours=1), 20.0),
            RuntimeBucket(NOW, 10.0),
        ),
    )
    result = update_runtime(state, False, NOW)
    assert result.runtime_24h_s == 60.0
    assert result.runtime_buckets[0].minute == floor
    assert len(result.runtime_buckets) == 3


def test_bucket_ending_exactly_at_window_floor_is_dropped() -> None:
    floor = NOW - timedelta(seconds=RUNTIME_WINDOW_S)
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=1),
        runtime_buckets=(RuntimeBucket(floor - timedelta(minutes=1), 60.0),),
    )
    result = update_runtime(state, False, NOW)
    assert result.runtime_buckets == ()
    assert result.runtime_24h_s == 0.0


def test_future_bucket_does_not_count() -> None:
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=1),
        runtime_buckets=(RuntimeBucket(NOW + timedelta(hours=1), 45.0),),
    )
    result = update_runtime(state, False, NOW)
    assert result.runtime_24h_s == 0.0


def test_runtime_is_capped_to_window() -> None:
    start = NOW - timedelta(seconds=RUNTIME_WINDOW_S, hours=1)
    state = update_runtime(DeviceState(), True, start)
    result = update_runtime(state, True, NOW)
    assert result.runtime_24h_s == float(RUNTIME_WINDOW_S)


def test_continuous_on_for_30_hours_matches_truth() -> None:
    start = NOW - timedelta(hours=30)
    events = [(start, True), (NOW, True)]
    state = replay(events)
    assert state.runtime_24h_s == float(RUNTIME_WINDOW_S)
    assert_matches_truth(state, events, NOW)


def test_no_runtime_stays_zero() -> None:
    events = [
        (NOW - timedelta(hours=30) + timedelta(minutes=index * 30), False) for index in range(61)
    ]
    state = replay(events)
    assert state.runtime_24h_s == 0.0
    assert state.runtime_buckets == ()
    assert_matches_truth(state, events, NOW)


def test_30s_toggles_3000_times_match_naive_truth() -> None:
    start = NOW - timedelta(seconds=3000 * 60)
    events: list[tuple[datetime, bool]] = []
    for index in range(3000):
        on_at = start + timedelta(seconds=index * 60)
        events.append((on_at, True))
        events.append((on_at + timedelta(seconds=30), False))
    state = replay(events)
    assert_matches_truth(state, events, NOW)
    truth = naive_runtime(events, NOW)
    assert abs(state.runtime_24h_s - truth) <= 60.0
    assert state.runtime_24h_s <= truth + 60.0


def test_7s_toggles_20000_times_match_naive_truth() -> None:
    start = NOW - timedelta(seconds=20000 * 10)
    events: list[tuple[datetime, bool]] = []
    for index in range(20000):
        on_at = start + timedelta(seconds=index * 10)
        events.append((on_at, True))
        events.append((on_at + timedelta(seconds=7), False))
    state = replay(events)
    assert_matches_truth(state, events, NOW)
    truth = naive_runtime(events, NOW)
    assert abs(state.runtime_24h_s - truth) <= 60.0
    assert state.runtime_24h_s <= truth + 60.0


def test_toggles_straddling_window_boundary_are_bounded() -> None:
    now = datetime(2026, 1, 15, 12, 0, 30, tzinfo=UTC)
    floor = now - timedelta(seconds=RUNTIME_WINDOW_S)
    events = [
        (floor - timedelta(minutes=5), False),
        (floor - timedelta(seconds=50), True),
        (floor + timedelta(seconds=20), False),
        (floor + timedelta(seconds=22), True),
        (floor + timedelta(seconds=28), False),
        (floor + timedelta(minutes=2), True),
        (floor + timedelta(minutes=2, seconds=7), False),
        (now, False),
    ]
    state = replay(events)
    assert_matches_truth(state, events, now)
    assert state.runtime_buckets[0] == RuntimeBucket(floor.replace(second=0, microsecond=0), 56.0)
    truth = naive_runtime(events, now)
    assert abs(state.runtime_24h_s - truth) <= 60.0
    assert state.runtime_24h_s <= truth + 60.0


def test_pre_window_runtime_in_straddling_minute_overcount_is_bounded() -> None:
    now = datetime(2026, 1, 15, 12, 0, 30, tzinfo=UTC)
    floor = now - timedelta(seconds=RUNTIME_WINDOW_S)
    events = [
        (floor - timedelta(minutes=5), False),
        (floor - timedelta(seconds=30), True),
        (floor - timedelta(seconds=20), False),
        (now, False),
    ]
    state = replay(events)
    assert_matches_truth(state, events, now)
    truth = naive_runtime(events, now)
    assert state.runtime_24h_s <= truth + 60.0
    assert state.runtime_24h_s <= 10.0


def test_many_buckets_are_capped_to_maximum_history() -> None:
    origin = NOW - timedelta(hours=30)
    events: list[tuple[datetime, bool]] = []
    for index in range(1500):
        on_at = origin + timedelta(minutes=index)
        events.append((on_at, True))
        events.append((on_at + timedelta(seconds=30), False))
    events.append((NOW, False))
    state = replay(events)
    assert len(state.runtime_buckets) <= MAX_RUNTIME_BUCKETS
    assert_matches_truth(state, events, NOW)


def test_update_runtime_preserves_persistent_fields() -> None:
    state = DeviceState(
        override=Override.OFF,
        manual_grace_until=NOW + timedelta(seconds=600),
    )
    result = update_runtime(state, True, NOW)
    assert result.override is Override.OFF
    assert result.manual_grace_until == NOW + timedelta(seconds=600)


def test_update_runtime_validates_arguments() -> None:
    state = DeviceState()
    with pytest.raises(ValidationError):
        update_runtime("state", True, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        update_runtime(state, 1, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        update_runtime(state, True, datetime(2026, 1, 15, 12, 0))
