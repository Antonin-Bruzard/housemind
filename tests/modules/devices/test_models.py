"""Validation tests for the devices module types (S3, S5)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.contract import Flexibility
from custom_components.housemind.core.validation import MAX_DURATION_S, ValidationError
from custom_components.housemind.modules.devices.logic import (
    MAX_RUNTIME_BUCKETS,
    RUNTIME_WINDOW_S,
    Action,
    DeviceConfig,
    DeviceState,
    Override,
    RuntimeBucket,
    RuntimeSegment,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
NAIVE = datetime(2026, 1, 15, 12, 0)


def make_config(**overrides: object) -> DeviceConfig:
    values: dict[str, object] = {
        "key": "water_heater",
        "entity_id": "switch.fake_device",
        "power_w": 2000.0,
    }
    values.update(overrides)
    return DeviceConfig(**values)  # type: ignore[arg-type]


def test_enum_values_are_stable() -> None:
    assert [item.value for item in Override] == ["auto", "on", "off"]
    assert [item.value for item in Action] == ["turn_on", "turn_off", "none"]


def test_device_config_defaults_are_valid() -> None:
    config = make_config()
    assert config.priority == 50
    assert config.min_on_s == 60
    assert config.min_off_s == 60
    assert config.hysteresis_w == 0.0
    assert config.base_flexibility is Flexibility.PREEMPTIBLE
    assert config.hc_fallback is True
    assert config.min_runtime_24h_s == 0
    assert config.manual_grace_s == 900


def test_device_config_accepts_bounds() -> None:
    config = make_config(
        power_w=100_000.0,
        priority=1,
        min_on_s=0,
        min_off_s=MAX_DURATION_S,
        hysteresis_w=100_000.0,
        base_flexibility=Flexibility.PROTECTED,
        hc_fallback=False,
        min_runtime_24h_s=RUNTIME_WINDOW_S,
        manual_grace_s=MAX_DURATION_S,
    )
    assert config.priority == 1


@pytest.mark.parametrize("field", ["key", "entity_id"])
@pytest.mark.parametrize("value", ["", "   ", None, 3])
def test_device_config_rejects_bad_text(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(**{field: value})


@pytest.mark.parametrize(
    "entity_id",
    [
        "switch",
        "switch.",
        ".device",
        "Switch.device",
        "switch.Fake",
        "switch.fake device",
        "switch.fake_device\n",
    ],
)
def test_device_config_rejects_bad_entity_id_format(entity_id: str) -> None:
    with pytest.raises(ValidationError):
        make_config(entity_id=entity_id)


@pytest.mark.parametrize("entity_id", ["switch.fake_device", "input_boolean.example"])
def test_device_config_accepts_entity_id_format(entity_id: str) -> None:
    assert make_config(entity_id=entity_id).entity_id == entity_id


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, -1.0, 100_000.5, True, "10"])
def test_device_config_rejects_bad_power(value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(power_w=value)


@pytest.mark.parametrize("value", [0, 101, 1.0, True])
def test_device_config_rejects_bad_priority(value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(priority=value)


@pytest.mark.parametrize("field", ["min_on_s", "min_off_s"])
@pytest.mark.parametrize("value", [-1, MAX_DURATION_S + 1, 1.0, True])
def test_device_config_rejects_bad_min_times(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(**{field: value})


@pytest.mark.parametrize("value", [math.nan, -1.0, 100_000.5, True])
def test_device_config_rejects_bad_hysteresis(value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(hysteresis_w=value)


def test_device_config_rejects_bad_flexibility() -> None:
    with pytest.raises(ValidationError):
        make_config(base_flexibility="preemptible")


@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_device_config_rejects_bad_hc_fallback(value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(hc_fallback=value)


@pytest.mark.parametrize("value", [-1, RUNTIME_WINDOW_S + 1, 1.5, True])
def test_device_config_rejects_bad_quota(value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(min_runtime_24h_s=value)


@pytest.mark.parametrize("value", [-1, MAX_DURATION_S + 1, 60.0, True])
def test_device_config_rejects_bad_grace(value: object) -> None:
    with pytest.raises(ValidationError):
        make_config(manual_grace_s=value)


def test_runtime_segment_validates_timestamps() -> None:
    segment = RuntimeSegment(NOW, NOW + timedelta(seconds=10))
    assert segment.end == NOW + timedelta(seconds=10)
    with pytest.raises(ValidationError):
        RuntimeSegment(NAIVE)
    with pytest.raises(ValidationError):
        RuntimeSegment(NOW, NAIVE)
    with pytest.raises(ValidationError):
        RuntimeSegment(NOW, NOW - timedelta(seconds=1))


def test_runtime_bucket_validates_minute_and_seconds() -> None:
    bucket = RuntimeBucket(NOW, 30.0)
    assert bucket.minute == NOW
    assert bucket.seconds == 30.0
    with pytest.raises(ValidationError):
        RuntimeBucket(NAIVE, 30.0)
    with pytest.raises(ValidationError):
        RuntimeBucket(NOW + timedelta(seconds=1), 30.0)
    with pytest.raises(ValidationError):
        RuntimeBucket(NOW, 0.0)
    with pytest.raises(ValidationError):
        RuntimeBucket(NOW, -1.0)
    with pytest.raises(ValidationError):
        RuntimeBucket(NOW, 60.5)
    with pytest.raises(ValidationError):
        RuntimeBucket(NOW, math.nan)


def test_device_state_defaults_are_valid() -> None:
    state = DeviceState()
    assert state.is_on is False
    assert state.measured_power_w is None
    assert state.last_change_at is None
    assert state.runtime_24h_s == 0.0
    assert state.runtime_segments == ()
    assert state.override is Override.AUTO
    assert state.manual_grace_until is None
    assert state.last_command_at is None
    assert state.last_commanded_on is None


def test_device_state_accepts_valid_values() -> None:
    segment = RuntimeSegment(NOW - timedelta(hours=1), None)
    bucket = RuntimeBucket(NOW - timedelta(minutes=5), 30.0)
    state = DeviceState(
        is_on=True,
        measured_power_w=1234.5,
        last_change_at=NOW,
        runtime_24h_s=float(RUNTIME_WINDOW_S),
        runtime_buckets=(bucket,),
        runtime_segments=(segment,),
        override=Override.ON,
        manual_grace_until=NOW + timedelta(seconds=900),
        last_command_at=NOW - timedelta(seconds=5),
        last_commanded_on=False,
    )
    assert state.runtime_buckets == (bucket,)
    assert state.runtime_segments == (segment,)


@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_device_state_rejects_bad_is_on(value: object) -> None:
    with pytest.raises(ValidationError):
        DeviceState(is_on=value)


@pytest.mark.parametrize("value", [math.nan, math.inf, -1.0, 100_000.5, True])
def test_device_state_rejects_bad_measured_power(value: object) -> None:
    with pytest.raises(ValidationError):
        DeviceState(measured_power_w=value)


def test_device_state_rejects_bad_timestamps() -> None:
    with pytest.raises(ValidationError):
        DeviceState(last_change_at=NAIVE)
    with pytest.raises(ValidationError):
        DeviceState(manual_grace_until=NAIVE)
    with pytest.raises(ValidationError):
        DeviceState(last_command_at=NAIVE)


@pytest.mark.parametrize("value", [math.nan, -1.0, RUNTIME_WINDOW_S + 0.5, True])
def test_device_state_rejects_bad_runtime(value: object) -> None:
    with pytest.raises(ValidationError):
        DeviceState(runtime_24h_s=value)


def test_device_state_rejects_bad_segments_and_buckets() -> None:
    with pytest.raises(ValidationError):
        DeviceState(runtime_segments=[RuntimeSegment(NOW)])  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DeviceState(runtime_segments=(object(),))  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DeviceState(runtime_buckets=[RuntimeBucket(NOW, 10.0)])  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DeviceState(runtime_buckets=(object(),))  # type: ignore[arg-type]


def test_device_state_rejects_too_many_buckets() -> None:
    origin = NOW - timedelta(minutes=MAX_RUNTIME_BUCKETS + 5)
    buckets = tuple(
        RuntimeBucket(origin + timedelta(minutes=index), 10.0)
        for index in range(MAX_RUNTIME_BUCKETS + 1)
    )
    with pytest.raises(ValidationError):
        DeviceState(runtime_buckets=buckets)


def test_device_state_enforces_open_segment_invariants() -> None:
    with pytest.raises(ValidationError):
        DeviceState(
            is_on=False,
            runtime_segments=(RuntimeSegment(NOW - timedelta(minutes=1), None),),
        )
    with pytest.raises(ValidationError):
        DeviceState(is_on=True)
    with pytest.raises(ValidationError):
        DeviceState(
            is_on=True,
            runtime_segments=(RuntimeSegment(NOW - timedelta(minutes=1), NOW),),
        )
    with pytest.raises(ValidationError):
        DeviceState(
            is_on=True,
            runtime_segments=(
                RuntimeSegment(NOW - timedelta(minutes=2), None),
                RuntimeSegment(NOW - timedelta(minutes=1), None),
            ),
        )


def test_device_state_rejects_on_without_open_segment() -> None:
    with pytest.raises(ValidationError):
        DeviceState(is_on=True, runtime_segments=())


def test_device_state_rejects_unordered_or_duplicate_buckets() -> None:
    with pytest.raises(ValidationError):
        DeviceState(
            runtime_buckets=(
                RuntimeBucket(NOW - timedelta(minutes=1), 10.0),
                RuntimeBucket(NOW - timedelta(minutes=2), 10.0),
            )
        )
    with pytest.raises(ValidationError):
        DeviceState(
            runtime_buckets=(
                RuntimeBucket(NOW - timedelta(minutes=2), 10.0),
                RuntimeBucket(NOW - timedelta(minutes=2), 20.0),
            )
        )


def test_device_state_rejects_bad_override_and_command_flag() -> None:
    with pytest.raises(ValidationError):
        DeviceState(override="auto")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DeviceState(last_commanded_on=1)  # type: ignore[arg-type]
