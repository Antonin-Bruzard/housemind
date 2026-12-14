"""Validated types for the devices module's pure logic."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .. import contract, validation

#: Sliding runtime window: only the last 24 hours of operation are remembered (S14).
RUNTIME_WINDOW_S = 24 * 3600
#: Hard cap on remembered per-minute runtime buckets to bound persisted state (S14).
MAX_RUNTIME_BUCKETS = RUNTIME_WINDOW_S // 60
#: Home Assistant entity id format: ``<domain>.<object>`` (S5).
ENTITY_ID_PATTERN = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]+")


class Override(StrEnum):
    """Manual force mode applied to a device."""

    AUTO = "auto"
    ON = "on"
    OFF = "off"


class Action(StrEnum):
    """Action the module may apply to the controlled entity."""

    TURN_ON = "turn_on"
    TURN_OFF = "turn_off"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class RuntimeSegment:
    """A bounded observation of continuous operation; ``end`` is open while on."""

    start: datetime
    end: datetime | None = None

    def __post_init__(self) -> None:
        start = validation.validate_timestamp(self.start, name="start")
        if self.end is not None:
            end = validation.validate_timestamp(self.end, name="end")
            if end < start:
                raise validation.ValidationError("end must not precede start")


@dataclass(frozen=True, slots=True)
class RuntimeBucket:
    """Runtime accumulated during one clock minute, timestamped at its start."""

    minute: datetime
    seconds: float

    def __post_init__(self) -> None:
        minute = validation.validate_timestamp(self.minute, name="minute")
        if minute.second != 0 or minute.microsecond != 0:
            raise validation.ValidationError("minute must be aligned to a minute")
        seconds = validation.validate_number(
            self.seconds, minimum=0.0, maximum=60.0, name="seconds"
        )
        if seconds <= 0.0:
            raise validation.ValidationError("seconds must be positive")


@dataclass(frozen=True, slots=True)
class DeviceConfig:
    """Static configuration of one device, bounded on every entry path (S3, S5)."""

    key: str
    entity_id: str
    power_w: float
    priority: int = 50
    min_on_s: int = 60
    min_off_s: int = 60
    hysteresis_w: float = 0.0
    base_flexibility: contract.Flexibility = contract.Flexibility.PREEMPTIBLE
    hc_fallback: bool = True
    min_runtime_24h_s: int = 0
    manual_grace_s: int = 900

    def __post_init__(self) -> None:
        validation.validate_text(self.key, name="key")
        entity_id = validation.validate_text(self.entity_id, name="entity_id")
        if not ENTITY_ID_PATTERN.fullmatch(entity_id):
            raise validation.ValidationError("entity_id must match <domain>.<object>")
        validation.validate_number(
            self.power_w, minimum=0.0, maximum=validation.MAX_POWER_W, name="power_w"
        )
        validation.validate_int(
            self.priority,
            minimum=validation.MIN_PRIORITY,
            maximum=validation.MAX_PRIORITY,
            name="priority",
        )
        validation.validate_int(
            self.min_on_s, minimum=0, maximum=validation.MAX_DURATION_S, name="min_on_s"
        )
        validation.validate_int(
            self.min_off_s, minimum=0, maximum=validation.MAX_DURATION_S, name="min_off_s"
        )
        validation.validate_number(
            self.hysteresis_w, minimum=0.0, maximum=validation.MAX_POWER_W, name="hysteresis_w"
        )
        if not isinstance(self.base_flexibility, contract.Flexibility):
            raise validation.ValidationError("base_flexibility must be a Flexibility value")
        if not isinstance(self.hc_fallback, bool):
            raise validation.ValidationError("hc_fallback must be a boolean")
        validation.validate_int(
            self.min_runtime_24h_s,
            minimum=0,
            maximum=RUNTIME_WINDOW_S,
            name="min_runtime_24h_s",
        )
        validation.validate_int(
            self.manual_grace_s, minimum=0, maximum=validation.MAX_DURATION_S, name="manual_grace_s"
        )


@dataclass(frozen=True, slots=True)
class DeviceState:
    """Observed and persisted state of one device.

    Observed fields: ``is_on``, optional ``measured_power_w`` and
    ``last_change_at``. Command tracking fields ``last_command_at`` and
    ``last_commanded_on`` distinguish our own switching from a manual action.
    Persisted fields: ``runtime_24h_s`` with its bounded per-minute
    ``runtime_buckets``, the exact open ``runtime_segments`` while on,
    ``override`` and ``manual_grace_until``.
    """

    is_on: bool = False
    measured_power_w: float | None = None
    last_change_at: datetime | None = None
    runtime_24h_s: float = 0.0
    runtime_buckets: tuple[RuntimeBucket, ...] = ()
    runtime_segments: tuple[RuntimeSegment, ...] = ()
    override: Override = Override.AUTO
    manual_grace_until: datetime | None = None
    last_command_at: datetime | None = None
    last_commanded_on: bool | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.is_on, bool):
            raise validation.ValidationError("is_on must be a boolean")
        if self.measured_power_w is not None:
            validation.validate_number(
                self.measured_power_w,
                minimum=0.0,
                maximum=validation.MAX_POWER_W,
                name="measured_power_w",
            )
        if self.last_change_at is not None:
            validation.validate_timestamp(self.last_change_at, name="last_change_at")
        validation.validate_number(
            self.runtime_24h_s,
            minimum=0.0,
            maximum=float(RUNTIME_WINDOW_S),
            name="runtime_24h_s",
        )
        if not isinstance(self.runtime_buckets, tuple):
            raise validation.ValidationError("runtime_buckets must be a tuple")
        if len(self.runtime_buckets) > MAX_RUNTIME_BUCKETS:
            raise validation.ValidationError("runtime_buckets exceeds the maximum length")
        for index, bucket in enumerate(self.runtime_buckets):
            if not isinstance(bucket, RuntimeBucket):
                raise validation.ValidationError(
                    "runtime_buckets must contain RuntimeBucket values"
                )
            if index > 0 and bucket.minute <= self.runtime_buckets[index - 1].minute:
                raise validation.ValidationError(
                    "runtime_buckets must be ordered by strictly increasing minute"
                )
        if not isinstance(self.runtime_segments, tuple):
            raise validation.ValidationError("runtime_segments must be a tuple")
        if len(self.runtime_segments) > 1:
            raise validation.ValidationError("runtime_segments holds at most the open segment")
        for segment in self.runtime_segments:
            if not isinstance(segment, RuntimeSegment):
                raise validation.ValidationError(
                    "runtime_segments must contain RuntimeSegment values"
                )
            if segment.end is not None:
                raise validation.ValidationError("closed runtime must be stored in runtime_buckets")
            if not self.is_on:
                raise validation.ValidationError("an open segment requires is_on to be true")
        if self.is_on and not self.runtime_segments:
            raise validation.ValidationError("an on device requires an open runtime segment")
        if not isinstance(self.override, Override):
            raise validation.ValidationError("override must be an Override value")
        if self.manual_grace_until is not None:
            validation.validate_timestamp(self.manual_grace_until, name="manual_grace_until")
        if self.last_command_at is not None:
            validation.validate_timestamp(self.last_command_at, name="last_command_at")
        if self.last_commanded_on is not None and not isinstance(self.last_commanded_on, bool):
            raise validation.ValidationError("last_commanded_on must be a boolean or None")
