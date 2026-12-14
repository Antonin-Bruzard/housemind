"""Frozen contract between the energy arbiter and consumer modules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable


class Flexibility(StrEnum):
    """Flexibility levels allowed by the v1 contract."""

    PREEMPTIBLE = "preemptible"
    PROTECTED = "protected"
    FORCED = "forced"


class Reason(StrEnum):
    """Stable reason codes for grants and refusals."""

    OK = "ok"
    NO_DEMAND = "no_demand"
    INSUFFICIENT_POWER = "insufficient_power"
    MIN_ON = "min_on"
    MIN_OFF = "min_off"
    PREEMPTED = "preempted"
    SENSORS_UNAVAILABLE = "sensors_unavailable"
    GRID_LIMIT = "grid_limit"
    STALE_DEMAND = "stale_demand"
    INVALID_DEMAND = "invalid_demand"


@dataclass(frozen=True, slots=True)
class Demand:
    """A consumer's power request for one cycle."""

    key: str
    module: str
    priority: int
    power_w: float
    wants_power: bool
    active: bool
    flexibility: Flexibility
    min_on_s: int
    min_off_s: int
    hysteresis_w: float
    declared_at: datetime


@dataclass(frozen=True, slots=True)
class Grant:
    """The arbiter's decision for one consumer.

    ``preempted_by`` identifies the consumer that caused a preemption as
    ``"<module>:<key>"``; it is an empty string when the consumer was not
    preempted.
    """

    key: str
    granted: bool
    reason: Reason
    reserved_w: float = 0.0
    preempted_by: str = ""


@runtime_checkable
class ConsumerModule(Protocol):
    """Protocol implemented by every consumer module."""

    @property
    def module_id(self) -> str: ...

    @property
    def interval_s(self) -> float:
        """Nominal cycle interval of the module in seconds (> 0)."""
        ...

    async def async_setup(self, host: object) -> None:
        """Set up the module; ``host`` is the HomeAssistant instance supplied by the adapter."""
        ...

    async def async_unload(self) -> None: ...

    def declare(self, now: datetime) -> list[Demand]: ...

    def apply(self, grants: list[Grant], now: datetime) -> None: ...
