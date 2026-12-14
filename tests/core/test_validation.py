"""Validation tests for core.validation."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta, timezone

import pytest

from custom_components.housemind.core.contract import Demand, Flexibility
from custom_components.housemind.core.validation import (
    MAX_DURATION_S,
    MAX_POWER_W,
    MAX_PRIORITY,
    MIN_PRIORITY,
    ValidationError,
    is_stale,
    validate_age,
    validate_demand,
    validate_int,
    validate_number,
    validate_text,
    validate_timestamp,
)
from tests.fake_module import make_demand

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def test_validate_number_accepts_bounded_values() -> None:
    assert validate_number(10, minimum=0, maximum=100) == 10.0
    assert validate_number(12.5, minimum=0, maximum=100) == 12.5
    assert validate_number(0, minimum=0, maximum=0) == 0.0


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_validate_number_rejects_non_finite(value: float) -> None:
    with pytest.raises(ValidationError):
        validate_number(value, minimum=0, maximum=10)


@pytest.mark.parametrize("value", [-1, 11])
def test_validate_number_rejects_out_of_bounds(value: float) -> None:
    with pytest.raises(ValidationError):
        validate_number(value, minimum=0, maximum=10)


@pytest.mark.parametrize("value", [True, False, "5", None, [1]])
def test_validate_number_rejects_wrong_types(value: object) -> None:
    with pytest.raises(ValidationError):
        validate_number(value, minimum=0, maximum=10)


def test_validate_int_accepts_bounded_values() -> None:
    assert validate_int(1, minimum=MIN_PRIORITY, maximum=MAX_PRIORITY) == 1
    assert validate_int(100, minimum=MIN_PRIORITY, maximum=MAX_PRIORITY) == 100


@pytest.mark.parametrize("value", [0, 101, 1.0, True, "1", None])
def test_validate_int_rejects_invalid(value: object) -> None:
    with pytest.raises(ValidationError):
        validate_int(value, minimum=MIN_PRIORITY, maximum=MAX_PRIORITY)


def test_validate_text_rejects_empty() -> None:
    assert validate_text("key") == "key"
    for value in ["", "   ", None, 3]:
        with pytest.raises(ValidationError):
            validate_text(value)


def test_validate_timestamp_requires_timezone() -> None:
    assert validate_timestamp(NOW) == NOW
    assert validate_timestamp(datetime(2026, 1, 15, tzinfo=timezone(timedelta(hours=2))))
    for value in [datetime(2026, 1, 15, 12, 0), "2026-01-15T12:00:00+00:00", None]:
        with pytest.raises(ValidationError):
            validate_timestamp(value)


def test_validate_age_accepts_fresh_timestamp() -> None:
    assert validate_age(NOW - timedelta(seconds=10), NOW, max_age_s=30) == 10.0
    assert validate_age(NOW, NOW, max_age_s=30) == 0.0


def test_validate_age_rejects_stale_and_future() -> None:
    with pytest.raises(ValidationError):
        validate_age(NOW - timedelta(seconds=31), NOW, max_age_s=30)
    with pytest.raises(ValidationError):
        validate_age(NOW + timedelta(seconds=1), NOW, max_age_s=30)


def test_validate_age_rejects_bad_limit() -> None:
    with pytest.raises(ValidationError):
        validate_age(NOW, NOW, max_age_s=-1)
    with pytest.raises(ValidationError):
        validate_age(NOW, NOW, max_age_s=MAX_DURATION_S + 1)


def test_is_stale_boundaries() -> None:
    assert is_stale(NOW - timedelta(seconds=31), NOW, max_age_s=30) is True
    assert is_stale(NOW - timedelta(seconds=30), NOW, max_age_s=30) is False
    assert is_stale(NOW - timedelta(seconds=1), NOW, max_age_s=30) is False
    assert is_stale(NOW + timedelta(seconds=1), NOW, max_age_s=30) is True


def test_validate_demand_accepts_valid_demand() -> None:
    demand = make_demand(declared_at=NOW, flexibility=Flexibility.FORCED)
    assert validate_demand(demand) is demand


@pytest.mark.parametrize(
    "overrides",
    [
        {"key": ""},
        {"module": " "},
        {"priority": 0},
        {"priority": 101},
        {"priority": 1.5},
        {"power_w": -1.0},
        {"power_w": math.nan},
        {"power_w": math.inf},
        {"power_w": MAX_POWER_W + 1},
        {"wants_power": 1},
        {"active": "yes"},
        {"flexibility": "preemptible"},
        {"min_on_s": -1},
        {"min_on_s": MAX_DURATION_S + 1},
        {"min_off_s": -1},
        {"hysteresis_w": -0.1},
        {"hysteresis_w": math.nan},
        {"declared_at": datetime(2026, 1, 15, 12, 0)},
    ],
)
def test_validate_demand_rejects_invalid_fields(overrides: dict[str, object]) -> None:
    demand = make_demand(declared_at=NOW)
    data = {
        "key": demand.key,
        "module": demand.module,
        "priority": demand.priority,
        "power_w": demand.power_w,
        "wants_power": demand.wants_power,
        "active": demand.active,
        "flexibility": demand.flexibility,
        "min_on_s": demand.min_on_s,
        "min_off_s": demand.min_off_s,
        "hysteresis_w": demand.hysteresis_w,
        "declared_at": demand.declared_at,
    }
    data.update(overrides)
    candidate = Demand(**data)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        validate_demand(candidate)


def test_validate_demand_rejects_non_demand() -> None:
    with pytest.raises(ValidationError):
        validate_demand({"key": "device_a"})
