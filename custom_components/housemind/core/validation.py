"""Validation helpers for values crossing the core boundary."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from .contract import Demand, Flexibility

MIN_PRIORITY = 1
MAX_PRIORITY = 100
MAX_POWER_W = 100_000.0
MAX_DURATION_S = 604_800


class ValidationError(ValueError):
    """Raised when a value does not satisfy the contract."""


def _reject_bool(value: Any, name: str) -> None:
    if isinstance(value, bool):
        raise ValidationError(f"{name} must not be a boolean")


def validate_number(
    value: Any,
    *,
    minimum: float,
    maximum: float,
    name: str = "value",
) -> float:
    """Validate a finite number inside inclusive bounds."""
    _reject_bool(value, name)
    if not isinstance(value, (int, float)):
        raise ValidationError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValidationError(f"{name} must be finite")
    if number < minimum or number > maximum:
        raise ValidationError(f"{name} out of bounds")
    return number


def validate_int(
    value: Any,
    *,
    minimum: int,
    maximum: int,
    name: str = "value",
) -> int:
    """Validate an integer inside inclusive bounds."""
    _reject_bool(value, name)
    if not isinstance(value, int):
        raise ValidationError(f"{name} must be an integer")
    if value < minimum or value > maximum:
        raise ValidationError(f"{name} out of bounds")
    return value


def validate_text(value: Any, *, name: str = "value") -> str:
    """Validate a non-empty string."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{name} must be a non-empty string")
    return value


def validate_timestamp(value: Any, *, name: str = "timestamp") -> datetime:
    """Validate a timezone-aware datetime."""
    if not isinstance(value, datetime):
        raise ValidationError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError(f"{name} must be timezone-aware")
    return value


def _age_seconds(timestamp: Any, now: Any) -> float:
    declared = validate_timestamp(timestamp, name="timestamp")
    current = validate_timestamp(now, name="now")
    return (current - declared).total_seconds()


def validate_age(
    timestamp: Any,
    now: Any,
    *,
    max_age_s: float,
    name: str = "timestamp",
) -> float:
    """Return the age in seconds, rejecting future or too old timestamps."""
    age = _age_seconds(timestamp, now)
    limit = validate_number(max_age_s, minimum=0, maximum=MAX_DURATION_S, name="max_age_s")
    if age < 0:
        raise ValidationError(f"{name} is in the future")
    if age > limit:
        raise ValidationError(f"{name} is too old")
    return age


def is_stale(timestamp: Any, now: Any, *, max_age_s: float) -> bool:
    """Tell whether a timestamp is older than the allowed age."""
    age = _age_seconds(timestamp, now)
    limit = validate_number(max_age_s, minimum=0, maximum=MAX_DURATION_S, name="max_age_s")
    return age < 0 or age > limit


def validate_demand(demand: Any) -> Demand:
    """Validate and return a Demand, rejecting non-finite or out-of-bounds values."""
    if not isinstance(demand, Demand):
        raise ValidationError("demand must be a Demand instance")
    validate_text(demand.key, name="key")
    validate_text(demand.module, name="module")
    validate_int(demand.priority, minimum=MIN_PRIORITY, maximum=MAX_PRIORITY, name="priority")
    validate_number(demand.power_w, minimum=0.0, maximum=MAX_POWER_W, name="power_w")
    if not isinstance(demand.wants_power, bool):
        raise ValidationError("wants_power must be a boolean")
    if not isinstance(demand.active, bool):
        raise ValidationError("active must be a boolean")
    if not isinstance(demand.flexibility, Flexibility):
        raise ValidationError("flexibility must be a Flexibility value")
    validate_int(demand.min_on_s, minimum=0, maximum=MAX_DURATION_S, name="min_on_s")
    validate_int(demand.min_off_s, minimum=0, maximum=MAX_DURATION_S, name="min_off_s")
    validate_number(demand.hysteresis_w, minimum=0.0, maximum=MAX_POWER_W, name="hysteresis_w")
    validate_timestamp(demand.declared_at, name="declared_at")
    return demand


def validate_bool(value: Any, *, name: str = "value") -> bool:
    """Validate a boolean value."""
    if not isinstance(value, bool):
        raise ValidationError(f"{name} must be a boolean")
    return value
