"""Tests for the minimal arbiter cycle."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.allocator import ARBITER_INTERVAL_S, Arbiter
from custom_components.housemind.core.contract import Flexibility, Reason
from custom_components.housemind.core.validation import ValidationError
from tests.fake_module import FakeModule, make_demand

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def test_cycle_returns_one_grant_per_consumer_with_default_refusal() -> None:
    demands = [
        make_demand("device_a", declared_at=NOW),
        make_demand("device_b", declared_at=NOW, wants_power=False),
    ]
    module = FakeModule("fake", demands)
    arbiter = Arbiter()

    results = arbiter.run_cycle([module], NOW)

    assert list(results) == ["fake"]
    grants = results["fake"]
    assert [(g.key, g.granted, g.reason, g.reserved_w, g.preempted_by) for g in grants] == [
        ("device_a", False, Reason.INSUFFICIENT_POWER, 0.0, ""),
        ("device_b", False, Reason.NO_DEMAND, 0.0, ""),
    ]
    assert module.received_grants == [grants]


def test_cycle_accepts_protected_and_forced_demands() -> None:
    demands = [
        make_demand("device_a", declared_at=NOW, flexibility=Flexibility.PROTECTED),
        make_demand("device_b", declared_at=NOW, flexibility=Flexibility.FORCED),
    ]
    module = FakeModule("fake", demands)

    grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert [g.reason for g in grants] == [Reason.INSUFFICIENT_POWER, Reason.INSUFFICIENT_POWER]


def test_stale_demand_is_refused_with_stale_reason() -> None:
    stale = make_demand("old", declared_at=NOW - timedelta(seconds=31))
    fresh = make_demand("fresh", declared_at=NOW)
    module = FakeModule("fake", [stale, fresh])

    grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert grants[0].reason is Reason.STALE_DEMAND
    assert grants[0].granted is False
    assert grants[1].reason is Reason.INSUFFICIENT_POWER


def test_stale_threshold_is_three_times_interval() -> None:
    arbiter = Arbiter(interval_s=10.0)
    assert arbiter.max_age_s("anything") == 3 * ARBITER_INTERVAL_S

    tuned = Arbiter(interval_s=10.0, module_intervals_s={"fake": 60.0})
    assert tuned.max_age_s("fake") == 180.0
    assert tuned.max_age_s("other") == 30.0

    at_limit = make_demand("at_limit", declared_at=NOW - timedelta(seconds=180))
    past_limit = make_demand("past_limit", declared_at=NOW - timedelta(seconds=181))
    module = FakeModule("fake", [at_limit, past_limit])
    grants = tuned.run_cycle([module], NOW)["fake"]
    assert grants[0].reason is Reason.INSUFFICIENT_POWER
    assert grants[1].reason is Reason.STALE_DEMAND


def test_stale_demand_receives_stale_reason_even_without_wants_power() -> None:
    stale = make_demand(
        "old", declared_at=NOW - timedelta(seconds=100), wants_power=False
    )
    grants = Arbiter().run_cycle([FakeModule("fake", [stale])], NOW)["fake"]
    assert grants[0].reason is Reason.STALE_DEMAND


def test_invalid_demand_is_isolated(caplog: pytest.LogCaptureFixture) -> None:
    invalid = make_demand("bad", declared_at=NOW, priority=0)
    valid = make_demand("good", declared_at=NOW)
    module = FakeModule("fake", [invalid, valid])

    with caplog.at_level(logging.DEBUG):
        grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert [g.key for g in grants] == ["good"]
    assert any("invalid demand" in record.message for record in caplog.records)


def test_mismatched_module_and_duplicate_keys_are_ignored() -> None:
    wrong_module = make_demand("wrong", module="other", declared_at=NOW)
    first = make_demand("dup", declared_at=NOW, power_w=10.0)
    second = make_demand("dup", declared_at=NOW, power_w=20.0)
    module = FakeModule("fake", [wrong_module, first, second])

    grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert len(grants) == 1
    assert grants[0].key == "dup"


def test_module_exception_does_not_prevent_other_grants(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = FakeModule("broken", fail_declare=True)
    healthy = FakeModule(
        "healthy", [make_demand("device_a", module="healthy", declared_at=NOW)]
    )
    arbiter = Arbiter()

    with caplog.at_level(logging.ERROR):
        results = arbiter.run_cycle([broken, healthy], NOW)

    assert results["broken"] == []
    assert results["healthy"][0].reason is Reason.INSUFFICIENT_POWER
    assert healthy.received_grants
    assert any("failed to declare" in record.message for record in caplog.records)


def test_module_exception_after_previous_cycle_turns_previous_demands_off() -> None:
    demands = [make_demand("device_a", declared_at=NOW)]
    module = FakeModule("fake", demands)
    arbiter = Arbiter()
    arbiter.run_cycle([module], NOW)

    module.fail_declare = True
    results = arbiter.run_cycle([module], NOW + timedelta(seconds=10))

    grants = results["fake"]
    assert len(grants) == 1
    assert grants[0].key == "device_a"
    assert grants[0].granted is False
    assert grants[0].reason is Reason.NO_DEMAND


def test_apply_exception_is_isolated(caplog: pytest.LogCaptureFixture) -> None:
    broken = FakeModule(
        "broken",
        [make_demand("device_a", module="broken", declared_at=NOW)],
        fail_apply=True,
    )
    healthy = FakeModule(
        "healthy", [make_demand("device_b", module="healthy", declared_at=NOW)]
    )

    with caplog.at_level(logging.ERROR):
        results = Arbiter().run_cycle([broken, healthy], NOW)

    assert results["broken"][0].key == "device_a"
    assert results["healthy"][0].key == "device_b"
    assert healthy.received_grants
    assert any("failed to apply" in record.message for record in caplog.records)


def test_invalid_arguments_raise() -> None:
    with pytest.raises(ValidationError):
        Arbiter(interval_s=-1)
    with pytest.raises(ValidationError):
        Arbiter(module_intervals_s={"fake": -1})
    with pytest.raises(ValidationError):
        Arbiter().run_cycle([], datetime(2026, 1, 15, 12, 0))


def test_zero_interval_makes_any_positive_age_stale() -> None:
    demand = make_demand("a", declared_at=NOW - timedelta(seconds=1))
    module = FakeModule("fake", [demand])
    grants = Arbiter(interval_s=0).run_cycle([module], NOW)["fake"]
    assert grants[0].reason is Reason.STALE_DEMAND
