"""Sliding 24-hour runtime counter tests for the devices module (S14)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.validation import ValidationError
from custom_components.housemind.modules.devices.logic import (
    RUNTIME_WINDOW_S,
    DeviceState,
    Override,
    RuntimeSegment,
    update_runtime,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def test_first_observation_off_records_change_only() -> None:
    state = update_runtime(DeviceState(), False, NOW)
    assert state.is_on is False
    assert state.last_change_at == NOW
    assert state.runtime_24h_s == 0.0
    assert state.runtime_segments == ()


def test_first_observation_on_starts_open_segment() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    assert state.is_on is True
    assert state.last_change_at == NOW
    assert state.runtime_24h_s == 0.0
    assert state.runtime_segments == (RuntimeSegment(NOW, None),)


def test_continuous_on_accumulates_at_each_cycle() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    later = NOW + timedelta(minutes=10)
    state = update_runtime(state, True, later)
    assert state.is_on is True
    assert state.last_change_at == NOW
    assert state.runtime_24h_s == 600.0
    assert state.runtime_segments == (RuntimeSegment(NOW, None),)


def test_switch_on_then_off_closes_segment() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    state = update_runtime(state, False, NOW + timedelta(minutes=10))
    assert state.is_on is False
    assert state.last_change_at == NOW + timedelta(minutes=10)
    assert state.runtime_segments == (RuntimeSegment(NOW, NOW + timedelta(minutes=10)),)
    assert state.runtime_24h_s == 600.0
    later = NOW + timedelta(hours=2)
    state = update_runtime(state, False, later)
    assert state.runtime_24h_s == 600.0


def test_second_on_period_adds_to_counter() -> None:
    state = update_runtime(DeviceState(), True, NOW)
    state = update_runtime(state, False, NOW + timedelta(minutes=10))
    state = update_runtime(state, True, NOW + timedelta(hours=1))
    state = update_runtime(state, True, NOW + timedelta(hours=1, minutes=5))
    assert state.runtime_24h_s == 900.0
    assert len(state.runtime_segments) == 2
    assert state.runtime_segments[-1] == RuntimeSegment(NOW + timedelta(hours=1), None)


def test_sliding_window_drops_and_clips_old_segments() -> None:
    state = DeviceState(
        is_on=True,
        last_change_at=NOW - timedelta(hours=5),
        runtime_segments=(
            RuntimeSegment(NOW - timedelta(hours=27), NOW - timedelta(hours=26)),
            RuntimeSegment(NOW - timedelta(hours=25), NOW - timedelta(hours=23)),
            RuntimeSegment(NOW - timedelta(hours=5), NOW - timedelta(hours=3)),
            RuntimeSegment(NOW - timedelta(hours=2), None),
        ),
    )
    result = update_runtime(state, False, NOW)
    assert result.runtime_24h_s == 5 * 3600.0
    assert len(result.runtime_segments) == 3
    assert result.runtime_segments[0].start == NOW - timedelta(hours=25)


def test_segment_ending_exactly_at_window_floor_is_dropped() -> None:
    floor = NOW - timedelta(seconds=RUNTIME_WINDOW_S)
    state = DeviceState(runtime_segments=(RuntimeSegment(floor - timedelta(hours=1), floor),))
    result = update_runtime(state, False, NOW)
    assert result.runtime_segments == ()
    assert result.runtime_24h_s == 0.0


def test_future_segment_does_not_count() -> None:
    state = DeviceState(
        runtime_segments=(RuntimeSegment(NOW + timedelta(hours=1), NOW + timedelta(hours=2)),)
    )
    result = update_runtime(state, False, NOW)
    assert result.runtime_24h_s == 0.0


def test_runtime_is_capped_to_window() -> None:
    start = NOW - timedelta(seconds=RUNTIME_WINDOW_S, hours=1)
    state = DeviceState(runtime_segments=(RuntimeSegment(start, NOW),))
    result = update_runtime(state, False, NOW)
    assert result.runtime_24h_s == float(RUNTIME_WINDOW_S)


def test_segments_are_capped_to_maximum_history() -> None:
    origin = NOW - timedelta(hours=10)
    segments = tuple(
        RuntimeSegment(
            origin + timedelta(seconds=index * 10), origin + timedelta(seconds=index * 10 + 1)
        )
        for index in range(500)
    )
    state = DeviceState(is_on=False, last_change_at=NOW, runtime_segments=segments)
    result = update_runtime(state, True, NOW)
    assert len(result.runtime_segments) == 500
    assert result.runtime_24h_s == 500.0
    assert result.runtime_segments[-1] == RuntimeSegment(NOW, None)


def test_on_state_without_open_segment_handles_switch_off() -> None:
    state = DeviceState(is_on=True, last_change_at=NOW - timedelta(minutes=1))
    result = update_runtime(state, False, NOW)
    assert result.is_on is False
    assert result.last_change_at == NOW
    assert result.runtime_24h_s == 0.0


def test_off_state_with_closed_history_keeps_runtime() -> None:
    closed = RuntimeSegment(NOW - timedelta(minutes=10), NOW - timedelta(minutes=5))
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=1),
        runtime_segments=(closed,),
    )
    result = update_runtime(state, False, NOW)
    assert result.runtime_segments == (closed,)
    assert result.runtime_24h_s == 300.0


def test_update_runtime_preserves_persistent_fields() -> None:
    state = DeviceState(
        override=Override.OFF,
        manual_grace_until=NOW + timedelta(seconds=600),
    )
    result = update_runtime(state, True, NOW)
    assert result.override is Override.OFF
    assert result.manual_grace_until == NOW + timedelta(seconds=600)


def test_frequent_switching_compacts_without_undercount() -> None:
    origin = NOW - timedelta(hours=24)
    state = update_runtime(DeviceState(), False, origin)
    for index in range(1000):
        t_on = origin + timedelta(seconds=index * 86.4)
        state = update_runtime(state, True, t_on)
        state = update_runtime(state, False, t_on + timedelta(seconds=30))
    state = update_runtime(state, False, NOW)
    assert len(state.runtime_segments) <= 500
    assert abs(state.runtime_24h_s - 30_000.0) <= 1.0


def test_update_runtime_validates_arguments() -> None:
    state = DeviceState()
    with pytest.raises(ValidationError):
        update_runtime("state", True, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        update_runtime(state, 1, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        update_runtime(state, True, datetime(2026, 1, 15, 12, 0))
