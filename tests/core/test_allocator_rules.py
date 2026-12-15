"""Rule-by-rule tests for the core arbiter (A15-A20, A45 core)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.allocator import Arbiter
from custom_components.housemind.core.budget import (
    Budget,
    EnergyConfig,
    EnergyReadings,
    compute_budget,
)
from custom_components.housemind.core.contract import Flexibility, Grant, Reason
from custom_components.housemind.core.validation import ValidationError
from tests.fake_module import FakeModule, make_demand

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def make_budget(
    available_w: float = 0.0,
    *,
    base_load_w: float = 0.0,
    solar_w: float = 0.0,
    grid_import_w: float = 0.0,
    battery_discharge_w: float = 0.0,
    grid_max_w: float | None = None,
    fail_safe: bool = True,
    valid: bool = True,
    reason: Reason = Reason.OK,
) -> Budget:
    return Budget(
        available_w=available_w,
        base_load_w=base_load_w,
        valid=valid,
        reason=reason,
        grid_import_w=grid_import_w,
        solar_w=solar_w,
        battery_discharge_w=battery_discharge_w,
        grid_max_w=grid_max_w,
        fail_safe=fail_safe,
    )


def started_arbiter() -> Arbiter:
    arbiter = Arbiter()
    arbiter.run_cycle([], NOW)
    return arbiter


def grants_by_key(grants: list[Grant]) -> dict[str, Grant]:
    return {grant.key: grant for grant in grants}


# --- A15: six budget invariants -------------------------------------------


def test_a15_invariant_1_active_watt_counted_once() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("active", power_w=1000.0, active=True, declared_at=NOW),
            make_demand("new_a", power_w=500.0, min_on_s=0, declared_at=NOW),
            make_demand("new_b", power_w=1.0, priority=20, min_on_s=0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1500.0))["fake"])
    assert grants["active"].granted is True
    assert grants["active"].reserved_w == 1000.0
    assert grants["new_a"].granted is True
    assert grants["new_a"].reserved_w == 500.0
    assert grants["new_b"].granted is False


def test_a15_invariant_2_refused_active_stays_real_consumption() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("active", power_w=1000.0, active=True, min_on_s=0, declared_at=NOW),
            make_demand("new", power_w=100.0, priority=20, min_on_s=0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(500.0))["fake"])
    assert grants["active"].granted is False
    assert grants["active"].reserved_w == 0.0
    assert grants["new"].granted is False
    assert grants["new"].reason is Reason.INSUFFICIENT_POWER


def test_a15_invariant_3_granted_inactive_reserves_power() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("first", power_w=1000.0, declared_at=NOW),
            make_demand("second", power_w=300.0, priority=20, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1200.0))["fake"])
    assert grants["first"].granted is True
    assert grants["first"].reserved_w == 1000.0
    assert grants["second"].granted is False
    assert grants["second"].reason is Reason.INSUFFICIENT_POWER


def test_a15_invariant_4_forced_reserved_before_everything() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                priority=99,
                power_w=800.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
            make_demand("priority_one", priority=1, power_w=300.0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["forced"].granted is True
    assert grants["forced"].reserved_w == 800.0
    assert grants["priority_one"].granted is False
    assert grants["priority_one"].reason is Reason.INSUFFICIENT_POWER


def test_a15_invariant_5_no_demand_reserves_nothing() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("idle", wants_power=False, power_w=5000.0, declared_at=NOW),
            make_demand("active_wish", power_w=1000.0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["idle"].granted is False
    assert grants["idle"].reason is Reason.NO_DEMAND
    assert grants["idle"].reserved_w == 0.0
    assert grants["active_wish"].granted is True
    assert grants["active_wish"].reserved_w == 1000.0


def test_a15_invariant_6_inactive_grant_reserves_nominal_power() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [make_demand("nominal", power_w=1200.0, active=False, declared_at=NOW)],
    )
    granted = arbiter.run_cycle([module], NOW, make_budget(1200.0))["fake"][0]
    assert granted.granted is True
    assert granted.reserved_w == 1200.0

    module2 = FakeModule(
        "fake",
        [make_demand("nominal", power_w=1200.0, active=False, declared_at=NOW)],
    )
    refused = started_arbiter().run_cycle([module2], NOW, make_budget(1199.0))["fake"][0]
    assert refused.granted is False


# --- A16: ordering --------------------------------------------------------


def test_a16_priority_order_across_modules() -> None:
    arbiter = started_arbiter()
    low = FakeModule(
        "a", [make_demand("low", module="a", priority=20, power_w=800.0, declared_at=NOW)]
    )
    high = FakeModule(
        "b", [make_demand("high", module="b", priority=1, power_w=800.0, declared_at=NOW)]
    )
    results = arbiter.run_cycle([low, high], NOW, make_budget(1000.0))
    assert results["b"][0].granted is True
    assert results["a"][0].granted is False


def test_a16_equal_priority_keeps_already_granted_budget() -> None:
    arbiter = started_arbiter()
    first = FakeModule(
        "fake",
        [make_demand("z_granted", priority=10, power_w=1000.0, declared_at=NOW)],
    )
    arbiter.run_cycle([first], NOW, make_budget(1000.0))

    both = FakeModule(
        "fake",
        [
            make_demand("a_new", priority=10, power_w=1000.0, declared_at=NOW),
            make_demand("z_granted", priority=10, power_w=1000.0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(
        arbiter.run_cycle([both], NOW + timedelta(seconds=10), make_budget(1000.0))["fake"]
    )
    assert grants["z_granted"].granted is True
    assert grants["a_new"].granted is False


def test_a16_equal_priority_active_first() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("a_new", priority=10, power_w=1000.0, min_on_s=0, declared_at=NOW),
            make_demand(
                "z_active",
                priority=10,
                power_w=1000.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["z_active"].granted is True
    assert grants["a_new"].granted is False


def test_a16_stable_order_and_deterministic_result() -> None:
    arbiter1 = started_arbiter()
    module1 = FakeModule(
        "fake",
        [
            make_demand("b", priority=10, power_w=1000.0, declared_at=NOW),
            make_demand("a", priority=10, power_w=1000.0, declared_at=NOW),
        ],
    )
    grants1 = grants_by_key(arbiter1.run_cycle([module1], NOW, make_budget(1000.0))["fake"])

    arbiter2 = started_arbiter()
    module2 = FakeModule(
        "fake",
        [
            make_demand("a", priority=10, power_w=1000.0, declared_at=NOW),
            make_demand("b", priority=10, power_w=1000.0, declared_at=NOW),
        ],
    )
    grants2 = grants_by_key(arbiter2.run_cycle([module2], NOW, make_budget(1000.0))["fake"])
    assert grants1["a"].granted is True
    assert grants1["b"].granted is False
    assert grants1 == grants2


# --- A17: hysteresis and minimum durations --------------------------------


def test_a17_hysteresis_keeps_existing_grant() -> None:
    arbiter = Arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "device",
                power_w=1000.0,
                hysteresis_w=150.0,
                min_on_s=0,
                declared_at=NOW,
            )
        ],
    )
    arbiter.run_cycle([module], NOW, make_budget(1000.0))

    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            hysteresis_w=150.0,
            min_on_s=0,
            declared_at=NOW + timedelta(seconds=10),
        )
    ]
    kept = arbiter.run_cycle([module], NOW + timedelta(seconds=10), make_budget(900.0))["fake"][0]
    assert kept.granted is True
    assert kept.reason is Reason.OK

    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            hysteresis_w=150.0,
            min_on_s=0,
            declared_at=NOW + timedelta(seconds=20),
        )
    ]
    dropped = arbiter.run_cycle([module], NOW + timedelta(seconds=20), make_budget(800.0))["fake"][
        0
    ]
    assert dropped.granted is False
    assert dropped.reason is Reason.INSUFFICIENT_POWER


def test_a17_min_on_holds_grant_even_if_budget_or_demand_drops() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [make_demand("device", power_w=1000.0, min_on_s=60, declared_at=NOW)],
    )
    assert arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"][0].granted is True

    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            min_on_s=60,
            declared_at=NOW + timedelta(seconds=10),
        )
    ]
    held = arbiter.run_cycle([module], NOW + timedelta(seconds=10), make_budget(0.0))["fake"][0]
    assert held.granted is True
    assert held.reason is Reason.MIN_ON
    assert held.reserved_w == 1000.0

    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            wants_power=False,
            min_on_s=60,
            declared_at=NOW + timedelta(seconds=20),
        )
    ]
    held_no_demand = arbiter.run_cycle([module], NOW + timedelta(seconds=20), make_budget(1000.0))[
        "fake"
    ][0]
    assert held_no_demand.granted is True
    assert held_no_demand.reason is Reason.MIN_ON

    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            wants_power=False,
            min_on_s=60,
            declared_at=NOW + timedelta(seconds=61),
        )
    ]
    expired = arbiter.run_cycle([module], NOW + timedelta(seconds=61), make_budget(1000.0))["fake"][
        0
    ]
    assert expired.granted is False
    assert expired.reason is Reason.NO_DEMAND


def test_a17_min_off_blocks_restart() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "device",
                power_w=1000.0,
                min_on_s=0,
                min_off_s=30,
                declared_at=NOW,
            )
        ],
    )
    assert arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"][0].granted is True

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            min_on_s=0,
            min_off_s=30,
            declared_at=t1,
        )
    ]
    assert arbiter.run_cycle([module], t1, make_budget(0.0))["fake"][0].granted is False

    t2 = NOW + timedelta(seconds=20)
    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            min_on_s=0,
            min_off_s=30,
            declared_at=t2,
        )
    ]
    blocked = arbiter.run_cycle([module], t2, make_budget(1000.0))["fake"][0]
    assert blocked.granted is False
    assert blocked.reason is Reason.MIN_OFF

    t3 = NOW + timedelta(seconds=41)
    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            min_on_s=0,
            min_off_s=30,
            declared_at=t3,
        )
    ]
    restarted = arbiter.run_cycle([module], t3, make_budget(1000.0))["fake"][0]
    assert restarted.granted is True


# --- A18: preemption ------------------------------------------------------


def _active_lower_setup(
    *,
    budget_w: float,
    demands: list[object],
) -> tuple[Arbiter, datetime]:
    arbiter = Arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "low",
                priority=10,
                power_w=1000.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            )
        ],
    )
    arbiter.run_cycle([module], NOW, make_budget(budget_w))
    return arbiter, NOW + timedelta(seconds=10)


def test_a18_preemption_enough_or_nothing() -> None:
    arbiter, t1 = _active_lower_setup(budget_w=1000.0, demands=[])
    module = FakeModule(
        "fake",
        [
            make_demand(
                "high",
                priority=1,
                power_w=800.0,
                min_on_s=0,
                declared_at=t1,
            ),
            make_demand(
                "low",
                priority=10,
                power_w=1000.0,
                active=True,
                min_on_s=60,
                declared_at=t1,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(1000.0))["fake"])
    assert grants["high"].granted is True
    assert grants["low"].granted is False
    assert grants["low"].reason is Reason.PREEMPTED
    assert grants["low"].preempted_by == "fake:high"

    arbiter2, t2 = _active_lower_setup(budget_w=1000.0, demands=[])
    module2 = FakeModule(
        "fake",
        [
            make_demand(
                "high",
                priority=1,
                power_w=1200.0,
                min_on_s=0,
                declared_at=t2,
            ),
            make_demand(
                "low",
                priority=10,
                power_w=500.0,
                active=True,
                min_on_s=60,
                declared_at=t2,
            ),
        ],
    )
    grants2 = grants_by_key(arbiter2.run_cycle([module2], t2, make_budget(1000.0))["fake"])
    assert grants2["high"].granted is False
    assert grants2["high"].reason is Reason.INSUFFICIENT_POWER
    assert grants2["low"].granted is True
    assert grants2["low"].reason == Reason.OK


def test_a18_preemption_cuts_least_priority_first() -> None:
    arbiter = Arbiter()
    setup = FakeModule(
        "fake",
        [
            make_demand(
                "t1",
                priority=5,
                power_w=300.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            ),
            make_demand(
                "t2",
                priority=10,
                power_w=600.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            ),
        ],
    )
    arbiter.run_cycle([setup], NOW, make_budget(900.0))
    t1 = NOW + timedelta(seconds=10)
    module = FakeModule(
        "fake",
        [
            make_demand("high", priority=1, power_w=600.0, min_on_s=0, declared_at=t1),
            make_demand(
                "t1",
                priority=5,
                power_w=300.0,
                active=True,
                min_on_s=60,
                declared_at=t1,
            ),
            make_demand(
                "t2",
                priority=10,
                power_w=600.0,
                active=True,
                min_on_s=60,
                declared_at=t1,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(900.0))["fake"])
    assert grants["high"].granted is True
    assert grants["t2"].reason is Reason.PREEMPTED
    assert grants["t2"].preempted_by == "fake:high"
    assert grants["t1"].granted is True
    assert grants["t1"].reason is Reason.OK


def test_a18_preemption_removes_superfluous_cuts() -> None:
    arbiter = Arbiter()
    setup = FakeModule(
        "fake",
        [
            make_demand(
                "least",
                priority=30,
                power_w=500.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            ),
            make_demand(
                "middle",
                priority=20,
                power_w=700.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            ),
        ],
    )
    arbiter.run_cycle([setup], NOW, make_budget(1200.0))
    t1 = NOW + timedelta(seconds=10)
    module = FakeModule(
        "fake",
        [
            make_demand("high", priority=1, power_w=600.0, min_on_s=0, declared_at=t1),
            make_demand(
                "least",
                priority=30,
                power_w=500.0,
                active=True,
                min_on_s=60,
                declared_at=t1,
            ),
            make_demand(
                "middle",
                priority=20,
                power_w=700.0,
                active=True,
                min_on_s=60,
                declared_at=t1,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(1200.0))["fake"])
    assert grants["high"].granted is True
    assert grants["middle"].reason is Reason.PREEMPTED
    assert grants["least"].granted is True
    assert grants["least"].reason is Reason.OK


def test_a18_never_preempts_protected_or_forced() -> None:
    arbiter = Arbiter()
    setup = FakeModule(
        "fake",
        [
            make_demand(
                "protected",
                priority=10,
                power_w=1000.0,
                active=True,
                flexibility=Flexibility.PROTECTED,
                min_on_s=60,
                declared_at=NOW,
            )
        ],
    )
    arbiter.run_cycle([setup], NOW, make_budget(1000.0))
    t1 = NOW + timedelta(seconds=10)
    module = FakeModule(
        "fake",
        [
            make_demand("high", priority=1, power_w=800.0, min_on_s=0, declared_at=t1),
            make_demand(
                "protected",
                priority=10,
                power_w=1000.0,
                active=True,
                flexibility=Flexibility.PROTECTED,
                min_on_s=60,
                declared_at=t1,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(1000.0))["fake"])
    assert grants["high"].granted is False
    assert grants["protected"].granted is True

    arbiter2 = Arbiter()
    module2 = FakeModule(
        "fake",
        [
            make_demand("high", priority=1, power_w=800.0, min_on_s=0, declared_at=NOW),
            make_demand(
                "forced",
                priority=99,
                power_w=1000.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
        ],
    )
    grants2 = grants_by_key(arbiter2.run_cycle([module2], NOW, make_budget(1000.0))["fake"])
    assert grants2["forced"].granted is True
    assert grants2["high"].granted is False


def test_a18_no_oscillation_under_min_durations() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "low",
                priority=10,
                power_w=1000.0,
                min_on_s=60,
                min_off_s=30,
                declared_at=NOW,
            )
        ],
    )
    arbiter.run_cycle([module], NOW, make_budget(1000.0))

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand("high", priority=1, power_w=800.0, min_on_s=0, declared_at=t1),
        make_demand(
            "low",
            priority=10,
            power_w=1000.0,
            min_on_s=60,
            min_off_s=30,
            declared_at=t1,
        ),
    ]
    grants1 = grants_by_key(arbiter.run_cycle([module], t1, make_budget(1000.0))["fake"])
    assert grants1["high"].granted is False
    assert grants1["low"].granted is True
    assert grants1["low"].reason is Reason.MIN_ON

    t2 = NOW + timedelta(seconds=61)
    module.demands = [
        make_demand("high", priority=1, power_w=800.0, min_on_s=0, declared_at=t2),
        make_demand(
            "low",
            priority=10,
            power_w=1000.0,
            min_on_s=60,
            min_off_s=30,
            declared_at=t2,
        ),
    ]
    grants2 = grants_by_key(arbiter.run_cycle([module], t2, make_budget(1000.0))["fake"])
    assert grants2["high"].granted is True
    assert grants2["low"].reason is Reason.PREEMPTED

    t3 = NOW + timedelta(seconds=71)
    module.demands = [
        make_demand(
            "low",
            priority=10,
            power_w=1000.0,
            min_on_s=60,
            min_off_s=30,
            declared_at=t3,
        )
    ]
    grants3 = grants_by_key(arbiter.run_cycle([module], t3, make_budget(1000.0))["fake"])
    assert grants3["low"].reason is Reason.MIN_OFF

    t4 = NOW + timedelta(seconds=92)
    module.demands = [
        make_demand(
            "low",
            priority=10,
            power_w=1000.0,
            min_on_s=60,
            min_off_s=30,
            declared_at=t4,
        )
    ]
    grants4 = grants_by_key(arbiter.run_cycle([module], t4, make_budget(1000.0))["fake"])
    assert grants4["low"].granted is True


# --- A19: safeguards ------------------------------------------------------


def test_a19_grid_max_refuses_forced_grant() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced_big",
                priority=1,
                power_w=2000.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
            make_demand(
                "forced_ok",
                priority=2,
                power_w=500.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
        ],
    )
    budget = make_budget(available_w=10000.0, base_load_w=2000.0, solar_w=0.0, grid_max_w=3000.0)
    grants = grants_by_key(arbiter.run_cycle([module], NOW, budget)["fake"])
    assert grants["forced_big"].granted is False
    assert grants["forced_big"].reason is Reason.GRID_LIMIT
    assert grants["forced_ok"].granted is True


def test_a19_fail_safe_cuts_but_forced_stays_served() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("preemptible", priority=1, declared_at=NOW),
            make_demand(
                "protected",
                priority=2,
                flexibility=Flexibility.PROTECTED,
                declared_at=NOW,
            ),
            make_demand(
                "forced",
                priority=3,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
            make_demand("no_demand", priority=4, wants_power=False, declared_at=NOW),
        ],
    )
    invalid = make_budget(
        available_w=0.0,
        valid=False,
        reason=Reason.SENSORS_UNAVAILABLE,
        grid_max_w=None,
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, invalid)["fake"])
    assert grants["preemptible"].reason is Reason.SENSORS_UNAVAILABLE
    assert grants["preemptible"].granted is False
    assert grants["protected"].reason is Reason.SENSORS_UNAVAILABLE
    assert grants["protected"].granted is False
    assert grants["forced"].granted is True
    assert grants["no_demand"].reason is Reason.NO_DEMAND


def test_a19_invalid_budget_forced_respects_grid_limit() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                power_w=4000.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            )
        ],
    )
    invalid = make_budget(
        available_w=0.0,
        valid=False,
        reason=Reason.SENSORS_UNAVAILABLE,
        grid_max_w=3000.0,
    )
    grant = arbiter.run_cycle([module], NOW, invalid)["fake"][0]
    assert grant.granted is False
    assert grant.reason is Reason.GRID_LIMIT


def test_a19_fail_safe_disabled_keeps_existing_only() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("existing", power_w=500.0, min_on_s=0, declared_at=NOW),
            make_demand(
                "active",
                priority=2,
                power_w=500.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
        ],
    )
    arbiter.run_cycle([module], NOW, make_budget(1000.0))

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand("existing", power_w=500.0, min_on_s=0, declared_at=t1),
        make_demand(
            "active",
            priority=2,
            power_w=500.0,
            active=True,
            min_on_s=0,
            declared_at=t1,
        ),
        make_demand("new", priority=3, power_w=500.0, min_on_s=0, declared_at=t1),
    ]
    invalid = make_budget(
        available_w=0.0,
        valid=False,
        reason=Reason.SENSORS_UNAVAILABLE,
        fail_safe=False,
    )
    grants = grants_by_key(arbiter.run_cycle([module], t1, invalid)["fake"])
    assert grants["existing"].granted is True
    assert grants["existing"].reason is Reason.SENSORS_UNAVAILABLE
    assert grants["active"].granted is True
    assert grants["new"].granted is False
    assert grants["new"].reason is Reason.SENSORS_UNAVAILABLE


def test_a19_non_finite_demand_is_refused_without_failing_cycle() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("bad", power_w=math.nan, priority=1, declared_at=NOW),
            make_demand("good", power_w=500.0, priority=2, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["bad"].granted is False
    assert grants["bad"].reason is Reason.INVALID_DEMAND
    assert grants["good"].granted is True


def test_a19_forced_active_is_served_and_reserved() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced_active",
                power_w=800.0,
                active=True,
                flexibility=Flexibility.FORCED,
                min_on_s=0,
                declared_at=NOW,
            ),
            make_demand("other", priority=20, power_w=300.0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["forced_active"].granted is True
    assert grants["other"].granted is False


# --- A20: restart ---------------------------------------------------------


def test_a20_first_cycle_active_not_cut_and_no_preemption() -> None:
    arbiter = Arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "low",
                priority=10,
                power_w=1000.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            ),
            make_demand("high", priority=1, power_w=800.0, min_on_s=0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["low"].granted is True
    assert grants["low"].reason is Reason.OK
    assert grants["high"].granted is False
    assert grants["high"].reason is Reason.INSUFFICIENT_POWER
    assert grants["low"].preempted_by == ""


def test_a20_active_can_be_cut_on_next_cycle() -> None:
    arbiter = Arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "device",
                power_w=1000.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            )
        ],
    )
    first = arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"][0]
    assert first.granted is True

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            active=True,
            min_on_s=60,
            declared_at=t1,
        )
    ]
    second = arbiter.run_cycle([module], t1, make_budget(500.0))["fake"][0]
    assert second.granted is False
    assert second.reason is Reason.INSUFFICIENT_POWER


def test_a20_first_cycle_active_kept_even_with_zero_budget() -> None:
    arbiter = Arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "device",
                power_w=1000.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            )
        ],
    )
    grant = arbiter.run_cycle([module], NOW, make_budget(0.0))["fake"][0]
    assert grant.granted is True


def test_a20_first_cycle_no_turn_on_burst() -> None:
    arbiter = Arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand("first", priority=1, power_w=100.0, declared_at=NOW),
            make_demand("second", priority=2, power_w=100.0, declared_at=NOW),
            make_demand(
                "protected",
                priority=3,
                power_w=100.0,
                flexibility=Flexibility.PROTECTED,
                declared_at=NOW,
            ),
            make_demand(
                "forced",
                priority=4,
                power_w=100.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(5000.0))["fake"])
    assert grants["first"].granted is True
    assert grants["second"].granted is False
    assert grants["second"].reason is Reason.INSUFFICIENT_POWER
    assert grants["protected"].granted is False
    assert grants["forced"].granted is True

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand("first", priority=1, power_w=100.0, declared_at=t1),
        make_demand("second", priority=2, power_w=100.0, declared_at=t1),
        make_demand(
            "protected",
            priority=3,
            power_w=100.0,
            flexibility=Flexibility.PROTECTED,
            declared_at=t1,
        ),
        make_demand(
            "forced",
            priority=4,
            power_w=100.0,
            flexibility=Flexibility.FORCED,
            declared_at=t1,
        ),
    ]
    grants2 = grants_by_key(arbiter.run_cycle([module], t1, make_budget(5000.0))["fake"])
    assert all(grant.granted for grant in grants2.values())


def test_a20_first_cycle_forced_always_served() -> None:
    arbiter = Arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                power_w=1000.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            )
        ],
    )
    grant = arbiter.run_cycle([module], NOW, make_budget(0.0))["fake"][0]
    assert grant.granted is True


def test_a20_invalid_first_cycle_then_valid_keeps_single_turn_on() -> None:
    arbiter = Arbiter()
    invalid = make_budget(0.0, valid=False, reason=Reason.SENSORS_UNAVAILABLE)
    device_specs = [
        ("first", 1, 600.0),
        ("second", 2, 600.0),
        ("third", 3, 600.0),
    ]
    module = FakeModule(
        "fake",
        [
            make_demand(key, priority=prio, power_w=power, declared_at=NOW)
            for key, prio, power in device_specs
        ],
    )
    invalid_grants = grants_by_key(arbiter.run_cycle([module], NOW, invalid)["fake"])
    assert all(not grant.granted for grant in invalid_grants.values())

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand(key, priority=prio, power_w=power, declared_at=t1)
        for key, prio, power in device_specs
    ]
    valid_grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(5000.0))["fake"])
    assert sum(1 for grant in valid_grants.values() if grant.granted) == 1
    assert valid_grants["first"].granted is True
    assert valid_grants["second"].granted is False
    assert valid_grants["third"].granted is False

    t2 = t1 + timedelta(seconds=10)
    module.demands = [
        make_demand(key, priority=prio, power_w=power, declared_at=t2)
        for key, prio, power in device_specs
    ]
    later_grants = grants_by_key(arbiter.run_cycle([module], t2, make_budget(5000.0))["fake"])
    assert all(grant.granted for grant in later_grants.values())


def test_a20_multiple_invalid_cycles_keep_protection() -> None:
    arbiter = Arbiter()
    invalid = make_budget(0.0, valid=False, reason=Reason.SENSORS_UNAVAILABLE)
    module = FakeModule(
        "fake",
        [
            make_demand("first", priority=1, power_w=600.0, declared_at=NOW),
            make_demand("second", priority=2, power_w=600.0, declared_at=NOW),
            make_demand("third", priority=3, power_w=600.0, declared_at=NOW),
        ],
    )
    for step in range(3):
        t = NOW + timedelta(seconds=10 * step)
        module.demands = [
            make_demand(key, priority=prio, power_w=600.0, declared_at=t)
            for key, prio in (("first", 1), ("second", 2), ("third", 3))
        ]
        grants = grants_by_key(arbiter.run_cycle([module], t, invalid)["fake"])
        assert all(not grant.granted for grant in grants.values())

    t_valid = NOW + timedelta(seconds=30)
    module.demands = [
        make_demand(key, priority=prio, power_w=600.0, declared_at=t_valid)
        for key, prio in (("first", 1), ("second", 2), ("third", 3))
    ]
    grants = grants_by_key(arbiter.run_cycle([module], t_valid, make_budget(5000.0))["fake"])
    assert sum(1 for grant in grants.values() if grant.granted) == 1
    assert grants["first"].granted is True


def test_a20_forced_served_while_protection_pending_after_invalid_cycle() -> None:
    arbiter = Arbiter()
    invalid = make_budget(0.0, valid=False, reason=Reason.SENSORS_UNAVAILABLE)
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                priority=1,
                power_w=1000.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
            make_demand("first", priority=2, power_w=600.0, declared_at=NOW),
            make_demand("second", priority=3, power_w=600.0, declared_at=NOW),
        ],
    )
    arbiter.run_cycle([module], NOW, invalid)

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand(
            "forced",
            priority=1,
            power_w=1000.0,
            flexibility=Flexibility.FORCED,
            declared_at=t1,
        ),
        make_demand("first", priority=2, power_w=600.0, declared_at=t1),
        make_demand("second", priority=3, power_w=600.0, declared_at=t1),
    ]
    grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(5000.0))["fake"])
    assert grants["forced"].granted is True
    assert sum(1 for grant in grants.values() if grant.granted) == 2
    assert grants["first"].granted is True
    assert grants["second"].granted is False


# --- Budget validation and extra branches --------------------------------


def test_budget_validation_and_tentative_preemption_paths() -> None:
    with pytest.raises(ValidationError):
        Arbiter().run_cycle([], NOW, "bad")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Arbiter().run_cycle(
            [],
            NOW,
            Budget(
                available_w=100.0,
                base_load_w=0.0,
                valid=True,
                reason="ok",  # type: ignore[arg-type]
            ),
        )
    with pytest.raises(ValidationError):
        Arbiter().run_cycle(
            [],
            NOW,
            make_budget(available_w=math.nan),
        )


def test_preemption_of_granted_inactive_accord() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "low",
                priority=10,
                power_w=800.0,
                min_on_s=0,
                min_off_s=0,
                declared_at=NOW,
            )
        ],
    )
    arbiter.run_cycle([module], NOW, make_budget(1000.0))

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand(
            "high",
            priority=1,
            power_w=900.0,
            min_on_s=0,
            declared_at=t1,
        ),
        make_demand(
            "low",
            priority=10,
            power_w=800.0,
            min_on_s=0,
            min_off_s=0,
            declared_at=t1,
        ),
    ]
    grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(1000.0))["fake"])
    assert grants["high"].granted is True
    assert grants["low"].reason is Reason.PREEMPTED
    assert grants["low"].preempted_by == "fake:high"


def test_forced_grid_limit_rolls_back_tentative_reservation() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                priority=1,
                power_w=500.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            )
        ],
    )
    arbiter.run_cycle([module], NOW, make_budget(1000.0))

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand(
            "forced",
            priority=1,
            power_w=500.0,
            flexibility=Flexibility.FORCED,
            declared_at=t1,
        ),
        make_demand("other", priority=2, power_w=200.0, declared_at=t1),
    ]
    budget = make_budget(available_w=1000.0, base_load_w=0.0, solar_w=0.0, grid_max_w=400.0)
    grants = grants_by_key(arbiter.run_cycle([module], t1, budget)["fake"])
    assert grants["forced"].reason is Reason.GRID_LIMIT
    assert grants["forced"].granted is False


def test_unseen_granted_consumer_is_stopped() -> None:
    arbiter = started_arbiter()
    module = FakeModule("fake", [make_demand("gone", power_w=500.0, min_on_s=0, declared_at=NOW)])
    arbiter.run_cycle([module], NOW, make_budget(1000.0))

    t1 = NOW + timedelta(seconds=10)
    module.demands = []
    assert arbiter.run_cycle([module], t1, make_budget(1000.0))["fake"] == []
    module.demands = [make_demand("gone", power_w=500.0, min_off_s=30, min_on_s=0, declared_at=t1)]
    grant = arbiter.run_cycle([module], t1, make_budget(1000.0))["fake"][0]
    assert grant.reason is Reason.MIN_OFF


def test_active_requester_preempts_tentative_lower_accord() -> None:
    arbiter = Arbiter()
    setup = FakeModule(
        "fake",
        [
            make_demand(
                "high_active",
                priority=1,
                power_w=800.0,
                active=True,
                min_on_s=60,
                declared_at=NOW,
            ),
            make_demand(
                "low",
                priority=10,
                power_w=500.0,
                min_on_s=0,
                min_off_s=0,
                declared_at=NOW,
            ),
        ],
    )
    arbiter.run_cycle([setup], NOW, make_budget(1300.0))
    t1 = NOW + timedelta(seconds=10)
    module = FakeModule(
        "fake",
        [
            make_demand(
                "high_active",
                priority=1,
                power_w=800.0,
                active=True,
                min_on_s=60,
                declared_at=t1,
            ),
            make_demand(
                "low",
                priority=10,
                power_w=500.0,
                min_on_s=0,
                min_off_s=0,
                declared_at=t1,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], t1, make_budget(1000.0))["fake"])
    assert grants["high_active"].granted is True
    assert grants["low"].granted is False
    assert grants["low"].reason is Reason.PREEMPTED
    assert grants["low"].preempted_by == "fake:high_active"


def test_min_on_holds_active_grant() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [make_demand("device", power_w=1000.0, min_on_s=60, declared_at=NOW)],
    )
    arbiter.run_cycle([module], NOW, make_budget(1000.0))

    t1 = NOW + timedelta(seconds=10)
    module.demands = [
        make_demand(
            "device",
            power_w=1000.0,
            active=True,
            min_on_s=60,
            declared_at=t1,
        )
    ]
    grant = arbiter.run_cycle([module], t1, make_budget(0.0))["fake"][0]
    assert grant.granted is True
    assert grant.reason is Reason.MIN_ON


def test_a18_active_requester_cannot_preempt_active_but_checks_targets() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "high_active",
                priority=1,
                power_w=800.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
            make_demand(
                "low_active",
                priority=10,
                power_w=500.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["high_active"].granted is True
    assert grants["low_active"].granted is False


def test_a18_preempts_active_target_without_previous_grant() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "high",
                priority=1,
                power_w=800.0,
                min_on_s=0,
                declared_at=NOW,
            ),
            make_demand(
                "active_low",
                priority=10,
                power_w=1000.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["high"].granted is True
    assert grants["active_low"].reason is Reason.PREEMPTED
    assert grants["active_low"].preempted_by == "fake:high"


def test_a18_active_requester_skips_active_target_with_zero_freeable_power() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "a_high",
                priority=1,
                power_w=800.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
            make_demand(
                "b_high",
                priority=1,
                power_w=800.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
            make_demand(
                "low_active",
                priority=10,
                power_w=500.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, make_budget(1000.0))["fake"])
    assert grants["a_high"].granted is True
    assert grants["b_high"].granted is False
    assert grants["low_active"].granted is False


def test_a14_a15_budget_and_allocator_count_active_once() -> None:
    budget = compute_budget(
        EnergyConfig(margin_w=0.0),
        EnergyReadings(
            solar_w=2000.0,
            load_w=1500.0,
            battery_w=None,
            solar_at=NOW,
            load_at=NOW,
        ),
        active_power_w=1000.0,
        now=NOW,
    )
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "active",
                power_w=1000.0,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            ),
            make_demand("fits", power_w=500.0, min_on_s=0, declared_at=NOW),
            make_demand("overflow", priority=20, power_w=1.0, declared_at=NOW),
        ],
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, budget)["fake"])
    assert budget.available_w == 1500.0
    assert grants["active"].granted is True
    assert grants["fits"].granted is True
    assert grants["overflow"].granted is False


def test_state_and_last_demands_are_bounded_for_disappeared_consumers() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                f"key_{index}",
                power_w=10.0,
                min_on_s=0,
                min_off_s=30,
                declared_at=NOW,
            )
            for index in range(500)
        ],
    )
    arbiter.run_cycle([module], NOW, make_budget(10000.0))
    assert len(arbiter._states) == 500

    t1 = NOW + timedelta(seconds=10)
    module.demands = []
    arbiter.run_cycle([module], t1, make_budget(10000.0))
    assert len(arbiter._states) == 500

    t2 = NOW + timedelta(seconds=41)
    arbiter.run_cycle([module], t2, make_budget(10000.0))
    assert len(arbiter._states) == 0

    arbiter.run_cycle([], t2 + timedelta(seconds=10), make_budget(10000.0))
    assert arbiter._last_demands == {}


def test_invalid_budget_forced_uses_measured_load_for_grid_max() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                power_w=2000.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            )
        ],
    )
    invalid = make_budget(
        available_w=0.0,
        base_load_w=2500.0,
        valid=False,
        reason=Reason.SENSORS_UNAVAILABLE,
        grid_max_w=4000.0,
    )
    grant = arbiter.run_cycle([module], NOW, invalid)["fake"][0]
    assert grant.granted is False
    assert grant.reason is Reason.GRID_LIMIT


def test_invalid_budget_forced_without_load_uses_reservations_sum() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "first",
                priority=1,
                power_w=2500.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
            make_demand(
                "second",
                priority=2,
                power_w=2500.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            ),
        ],
    )
    invalid = make_budget(
        available_w=0.0,
        base_load_w=0.0,
        valid=False,
        reason=Reason.SENSORS_UNAVAILABLE,
        grid_max_w=4000.0,
    )
    grants = grants_by_key(arbiter.run_cycle([module], NOW, invalid)["fake"])
    assert grants["first"].granted is True
    assert grants["second"].granted is False
    assert grants["second"].reason is Reason.GRID_LIMIT


def test_invalid_budget_subtracts_active_power_once_for_grid_max() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                power_w=2000.0,
                flexibility=Flexibility.FORCED,
                active=True,
                min_on_s=0,
                declared_at=NOW,
            )
        ],
    )
    budget = compute_budget(
        EnergyConfig(grid_max_w=4000.0),
        EnergyReadings(
            solar_w=None,
            load_w=2500.0,
            load_at=NOW,
        ),
        active_power_w=2000.0,
        now=NOW,
    )
    grant = arbiter.run_cycle([module], NOW, budget)["fake"][0]
    assert budget.valid is False
    assert budget.base_load_w == 500.0
    assert grant.granted is True
    assert grant.reason is Reason.OK


def test_disappeared_consumer_state_removed_at_exact_min_off_boundary() -> None:
    arbiter = started_arbiter()
    module = FakeModule("fake", [make_demand("gone", power_w=500.0, min_off_s=30, declared_at=NOW)])
    arbiter.run_cycle([module], NOW, make_budget(1000.0))
    assert len(arbiter._states) == 1

    t1 = NOW + timedelta(seconds=10)
    module.demands = []
    arbiter.run_cycle([module], t1, make_budget(1000.0))
    assert len(arbiter._states) == 1

    exact = t1 + timedelta(seconds=30)
    arbiter.run_cycle([module], exact, make_budget(1000.0))
    assert arbiter._states == {}


def test_invalid_budget_forced_from_compute_budget_uses_measured_load() -> None:
    arbiter = started_arbiter()
    module = FakeModule(
        "fake",
        [
            make_demand(
                "forced",
                power_w=2000.0,
                flexibility=Flexibility.FORCED,
                declared_at=NOW,
            )
        ],
    )
    budget = compute_budget(
        EnergyConfig(grid_max_w=4000.0),
        EnergyReadings(
            solar_w=None,
            load_w=2500.0,
            load_at=NOW,
        ),
        active_power_w=0.0,
        now=NOW,
    )
    grant = arbiter.run_cycle([module], NOW, budget)["fake"][0]
    assert budget.valid is False
    assert grant.granted is False
    assert grant.reason is Reason.GRID_LIMIT
