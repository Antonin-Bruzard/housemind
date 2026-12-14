"""Tests for the minimal arbiter cycle."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.allocator import Arbiter
from custom_components.housemind.core.contract import Demand, Flexibility, Grant, Reason
from custom_components.housemind.core.validation import ValidationError
from tests.fake_module import FakeModule, make_demand

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


class _IntervalAttributeErrorModule:
    """Module whose ``interval_s`` property raises ``AttributeError``."""

    def __init__(self, module_id: str, demands: list[Demand]) -> None:
        self._module_id = module_id
        self.demands = demands
        self.received_grants: list[list[Grant]] = []

    @property
    def module_id(self) -> str:
        return self._module_id

    @property
    def interval_s(self) -> float:
        raise AttributeError("interval_s missing")

    async def async_setup(self, host: object) -> None:
        return None

    async def async_unload(self) -> None:
        return None

    def declare(self, now: datetime) -> list[Demand]:
        return self.demands

    def apply(self, grants: list[Grant], now: datetime) -> None:
        self.received_grants.append(list(grants))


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


def test_stale_threshold_is_three_times_module_interval() -> None:
    arbiter = Arbiter()
    default_module = FakeModule("fake")
    slow_module = FakeModule("fake", interval_s=60.0)
    assert arbiter.max_age_s(default_module) == 30.0
    assert arbiter.max_age_s(slow_module) == 180.0

    slow_at_31s = make_demand("slow", declared_at=NOW - timedelta(seconds=31))
    assert arbiter.run_cycle([FakeModule("fake", [slow_at_31s], interval_s=60.0)], NOW)[
        "fake"
    ][0].reason is Reason.INSUFFICIENT_POWER

    at_limit = make_demand("at_limit", declared_at=NOW - timedelta(seconds=180))
    past_limit = make_demand("past_limit", declared_at=NOW - timedelta(seconds=181))
    module = FakeModule("fake", [at_limit, past_limit], interval_s=60.0)
    grants = arbiter.run_cycle([module], NOW)["fake"]
    assert grants[0].reason is Reason.INSUFFICIENT_POWER
    assert grants[1].reason is Reason.STALE_DEMAND


def test_stale_demand_receives_stale_reason_even_without_wants_power() -> None:
    stale = make_demand(
        "old", declared_at=NOW - timedelta(seconds=100), wants_power=False
    )
    grants = Arbiter().run_cycle([FakeModule("fake", [stale])], NOW)["fake"]
    assert grants[0].reason is Reason.STALE_DEMAND


def test_invalid_demand_with_usable_key_receives_invalid_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    invalid = make_demand("bad", declared_at=NOW, priority=0)
    valid = make_demand("good", declared_at=NOW)
    module = FakeModule("fake", [invalid, valid])

    with caplog.at_level(logging.DEBUG):
        grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert [(g.key, g.reason) for g in grants] == [
        ("bad", Reason.INVALID_DEMAND),
        ("good", Reason.INSUFFICIENT_POWER),
    ]
    assert any("Invalid demand" in record.message for record in caplog.records)


def test_demand_with_unusable_key_is_ignored() -> None:
    valid = make_demand("ok", declared_at=NOW)
    blank_key = make_demand("   ", declared_at=NOW)
    bad_key = Demand(
        key=123,  # type: ignore[arg-type]
        module="fake",
        priority=10,
        power_w=100.0,
        wants_power=True,
        active=False,
        flexibility=Flexibility.PREEMPTIBLE,
        min_on_s=0,
        min_off_s=0,
        hysteresis_w=0.0,
        declared_at=NOW,
    )
    non_demand = object()
    module = FakeModule("fake", [valid, blank_key, bad_key, non_demand])  # type: ignore[list-item]

    grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert [g.key for g in grants] == ["ok"]


def test_mismatched_module_and_duplicate_keys_receive_invalid_reason() -> None:
    wrong_module = make_demand("wrong", module="other", declared_at=NOW)
    first = make_demand("dup", declared_at=NOW, power_w=10.0)
    second = make_demand("dup", declared_at=NOW, power_w=20.0)
    module = FakeModule("fake", [wrong_module, first, second])

    grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert [(g.key, g.reason) for g in grants] == [
        ("wrong", Reason.INVALID_DEMAND),
        ("dup", Reason.INVALID_DEMAND),
    ]


def test_duplicate_key_refused_once_with_single_grant() -> None:
    demands = [
        make_demand("dup", declared_at=NOW, power_w=10.0),
        make_demand("dup", declared_at=NOW, power_w=20.0),
        make_demand("dup", declared_at=NOW, power_w=30.0),
        make_demand("ok", declared_at=NOW),
    ]
    module = FakeModule("fake", demands)

    grants = Arbiter().run_cycle([module], NOW)["fake"]

    assert [g.key for g in grants].count("dup") == 1
    assert [(g.key, g.reason) for g in grants] == [
        ("dup", Reason.INVALID_DEMAND),
        ("ok", Reason.INSUFFICIENT_POWER),
    ]


def test_module_with_invalid_interval_does_not_block_other_modules(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bad = FakeModule(
        "bad",
        [
            make_demand("bad_a", module="bad", declared_at=NOW),
            make_demand("bad_b", module="bad", declared_at=NOW, wants_power=False),
        ],
        interval_s=0.0,
    )
    healthy = FakeModule(
        "healthy", [make_demand("good", module="healthy", declared_at=NOW)]
    )

    with caplog.at_level(logging.ERROR):
        results = Arbiter().run_cycle([bad, healthy], NOW)

    assert [(g.key, g.granted, g.reason) for g in results["bad"]] == [
        ("bad_a", False, Reason.INVALID_DEMAND),
        ("bad_b", False, Reason.INVALID_DEMAND),
    ]
    assert [(g.key, g.granted, g.reason) for g in results["healthy"]] == [
        ("good", False, Reason.INSUFFICIENT_POWER)
    ]
    assert healthy.received_grants
    assert any("interval_s" in record.message for record in caplog.records)


def test_interval_s_attribute_error_isolated_to_faulty_module(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bad = _IntervalAttributeErrorModule(
        "bad",
        [
            make_demand("bad_a", module="bad", declared_at=NOW),
            make_demand("bad_b", module="bad", declared_at=NOW, wants_power=False),
        ],
    )
    healthy = FakeModule(
        "healthy", [make_demand("good", module="healthy", declared_at=NOW)]
    )

    with caplog.at_level(logging.ERROR):
        results = Arbiter().run_cycle([bad, healthy], NOW)

    assert [(g.key, g.granted, g.reason) for g in results["bad"]] == [
        ("bad_a", False, Reason.INVALID_DEMAND),
        ("bad_b", False, Reason.INVALID_DEMAND),
    ]
    assert bad.received_grants == [results["bad"]]
    assert [(g.key, g.granted, g.reason) for g in results["healthy"]] == [
        ("good", False, Reason.INSUFFICIENT_POWER)
    ]
    assert healthy.received_grants == [results["healthy"]]
    assert any(
        "bad" in record.message and "interval_s" in record.message
        for record in caplog.records
    )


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
        Arbiter().run_cycle([], datetime(2026, 1, 15, 12, 0))


@pytest.mark.parametrize("interval", [0.0, -1.0, float("nan"), float("inf"), 3601.0])
def test_module_interval_must_be_positive_and_bounded(interval: float) -> None:
    module = FakeModule("fake", interval_s=interval)
    with pytest.raises(ValidationError):
        Arbiter().max_age_s(module)
