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
    parse_preempted_by,
    preempted_by_ref,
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


def test_grant_defaults() -> None:
    grant = Grant(key="device_a", granted=False, reason=Reason.NO_DEMAND)
    assert grant.reserved_w == 0.0
    assert grant.preempted_by == ""
    with pytest.raises(FrozenInstanceError):
        grant.granted = True  # type: ignore[misc]


def test_preempted_by_ref_round_trip() -> None:
    ref = preempted_by_ref("devices", "device_b")
    assert ref == "devices:device_b"
    assert parse_preempted_by(ref) == ("devices", "device_b")

    with_colon = preempted_by_ref("devices", "zone:key:1")
    assert with_colon == "devices:zone:key:1"
    assert parse_preempted_by(with_colon) == ("devices", "zone:key:1")


@pytest.mark.parametrize(
    ("module", "key"),
    [
        ("", "device_b"),
        ("   ", "device_b"),
        ("devices", ""),
        ("devices", "   "),
        ("dev:ices", "device_b"),
        (" devices", "device_b"),
        ("devices ", "device_b"),
        ("\tdevices", "device_b"),
        ("devices", " device_b"),
        ("devices", "device_b "),
        ("devices", "device_b\t"),
        (123, "device_b"),
        ("devices", 123),
    ],
)
def test_preempted_by_ref_rejects_invalid_inputs(module: object, key: object) -> None:
    with pytest.raises(ValueError):
        preempted_by_ref(module, key)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "ref",
    ["", "devices", ":", "devices:", ":device_b", "  :device_b", "devices:  ", 123],
)
def test_parse_preempted_by_rejects_invalid_inputs(ref: object) -> None:
    with pytest.raises(ValueError):
        parse_preempted_by(ref)  # type: ignore[arg-type]


def test_demand_is_hashable() -> None:
    assert len({make_demand(declared_at=NOW), make_demand(declared_at=NOW)}) == 1


def test_fake_module_implements_protocol() -> None:
    module = FakeModule()
    assert isinstance(module, ConsumerModule)
    assert module.module_id == "fake"
