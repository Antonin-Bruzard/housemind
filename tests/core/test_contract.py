"""Contract tests for core.contract."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from custom_components.housemind.core.contract import (
    ConsumerModule,
    Flexibility,
    Grant,
    Reason,
)
from tests.fake_module import FakeModule, make_demand

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def test_flexibility_has_only_three_levels() -> None:
    assert [item.value for item in Flexibility] == ["preemptible", "protected", "forced"]


def test_reason_codes_are_stable_strings() -> None:
    assert [item.value for item in Reason] == [
        "ok",
        "no_demand",
        "insufficient_power",
        "min_on",
        "min_off",
        "preempted",
        "sensors_unavailable",
        "grid_limit",
        "stale_demand",
        "invalid_demand",
    ]


def test_demand_fields_and_immutability() -> None:
    demand = make_demand(declared_at=NOW)
    assert demand.key == "device_a"
    assert demand.module == "fake"
    assert demand.priority == 10
    assert demand.power_w == 1200.0
    assert demand.wants_power is True
    assert demand.active is False
    assert demand.flexibility is Flexibility.PREEMPTIBLE
    assert demand.min_on_s == 60
    assert demand.min_off_s == 30
    assert demand.hysteresis_w == 50.0
    assert demand.declared_at == NOW
    with pytest.raises(FrozenInstanceError):
        demand.power_w = 0.0  # type: ignore[misc]


def test_grant_defaults_and_preempted_by_format() -> None:
    grant = Grant(key="device_a", granted=False, reason=Reason.NO_DEMAND)
    assert grant.reserved_w == 0.0
    assert grant.preempted_by == ""
    preempted = Grant(
        key="device_a", granted=False, reason=Reason.PREEMPTED, preempted_by="devices:device_b"
    )
    module, key = preempted.preempted_by.split(":", 1)
    assert (module, key) == ("devices", "device_b")
    with pytest.raises(FrozenInstanceError):
        grant.granted = True  # type: ignore[misc]


def test_demand_is_hashable() -> None:
    assert len({make_demand(declared_at=NOW), make_demand(declared_at=NOW)}) == 1


def test_fake_module_implements_protocol() -> None:
    module = FakeModule()
    assert isinstance(module, ConsumerModule)
    assert module.module_id == "fake"
