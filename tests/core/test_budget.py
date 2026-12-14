"""Tests for core.budget: A14, A19 invalid budget, S3, S20."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.budget import (
    EnergyConfig,
    EnergyMode,
    EnergyReadings,
    compute_budget,
)
from custom_components.housemind.core.contract import Reason
from custom_components.housemind.core.validation import (
    MAX_DURATION_S,
    MAX_POWER_W,
    ValidationError,
    validate_bool,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def make_readings(**overrides: object) -> EnergyReadings:
    data: dict[str, object] = {
        "solar_w": 2000.0,
        "load_w": 1500.0,
        "grid_w": 0.0,
        "battery_soc": 80.0,
        "battery_w": 0.0,
        "solar_at": NOW,
        "load_at": NOW,
        "grid_at": NOW,
        "battery_soc_at": NOW,
        "battery_w_at": NOW,
    }
    data.update(overrides)
    return EnergyReadings(**data)  # type: ignore[arg-type]


def test_a14_estimated_base_load_excludes_active_consumers() -> None:
    budget = compute_budget(
        EnergyConfig(margin_w=0.0),
        make_readings(solar_w=2000.0, load_w=1500.0, battery_w=None),
        active_power_w=1000.0,
        now=NOW,
    )

    assert budget.valid is True
    assert budget.reason is Reason.OK
    assert budget.base_load_w == 500.0
    assert budget.available_w == 1500.0
    assert budget.grid_import_w == -500.0


def test_a14_estimated_margin_is_subtracted() -> None:
    budget = compute_budget(
        EnergyConfig(margin_w=100.0),
        make_readings(solar_w=1000.0, load_w=0.0, battery_w=None),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.available_w == 900.0


def test_a14_battery_discharge_semantics() -> None:
    config = EnergyConfig(margin_w=0.0, soc_min=20.0)
    discharging = compute_budget(
        config,
        make_readings(solar_w=1000.0, load_w=0.0, battery_w=-800.0, battery_soc=50.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert discharging.battery_discharge_w == 800.0
    assert discharging.available_w == 1800.0
    assert discharging.grid_import_w == -1800.0

    charging = compute_budget(
        config,
        make_readings(solar_w=1000.0, load_w=0.0, battery_w=800.0, battery_soc=50.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert charging.battery_discharge_w == 0.0
    assert charging.available_w == 1000.0
    assert charging.grid_import_w == -200.0


def test_a14_battery_soc_floor_blocks_discharge() -> None:
    budget = compute_budget(
        EnergyConfig(margin_w=0.0, soc_min=30.0),
        make_readings(solar_w=0.0, load_w=0.0, battery_w=-2000.0, battery_soc=25.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.battery_discharge_w == 0.0
    assert budget.available_w == 0.0


def test_a14_battery_discharge_forbidden() -> None:
    budget = compute_budget(
        EnergyConfig(margin_w=0.0, allow_discharge=False),
        make_readings(solar_w=0.0, load_w=0.0, battery_w=-2000.0, battery_soc=80.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.battery_discharge_w == 0.0


def test_a14_battery_charging_deadband_blocks_budget() -> None:
    config = EnergyConfig(margin_w=0.0, charge_deadband_w=50.0)
    charging = compute_budget(
        config,
        make_readings(solar_w=0.0, load_w=0.0, battery_w=51.0, battery_soc=80.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert charging.battery_discharge_w == 0.0

    at_rest = compute_budget(
        config,
        make_readings(solar_w=0.0, load_w=0.0, battery_w=30.0, battery_soc=80.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert at_rest.battery_discharge_w == 0.0


def test_a14_battery_discharge_cap() -> None:
    budget = compute_budget(
        EnergyConfig(margin_w=0.0, discharge_cap_w=1500.0),
        make_readings(solar_w=0.0, load_w=0.0, battery_w=-4000.0, battery_soc=80.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.battery_discharge_w == 1500.0


def test_a14_battery_missing_or_invalid_is_ignored() -> None:
    config = EnergyConfig(margin_w=0.0)
    for readings in [
        make_readings(solar_w=0.0, load_w=0.0, battery_w=None, battery_soc=80.0),
        make_readings(solar_w=0.0, load_w=0.0, battery_w=-800.0, battery_soc=None),
        make_readings(solar_w=0.0, load_w=0.0, battery_w=math.nan, battery_soc=80.0),
        make_readings(solar_w=0.0, load_w=0.0, battery_w=-800.0, battery_soc=150.0),
        make_readings(
            solar_w=0.0,
            load_w=0.0,
            battery_w=-800.0,
            battery_soc=80.0,
            battery_w_at=NOW - timedelta(seconds=31),
        ),
        make_readings(
            solar_w=0.0,
            load_w=0.0,
            battery_w=-800.0,
            battery_soc=80.0,
            battery_soc_at=None,
        ),
    ]:
        budget = compute_budget(config, readings, active_power_w=0.0, now=NOW)
        assert budget.valid is True
        assert budget.battery_discharge_w == 0.0


def test_a14_measured_grid_budget_and_appoint() -> None:
    budget = compute_budget(
        EnergyConfig(
            mode=EnergyMode.GRID,
            margin_w=100.0,
            battery_use_cap=True,
            discharge_cap_w=1000.0,
            soc_min=20.0,
        ),
        make_readings(
            solar_w=1817.0,
            load_w=3482.0,
            grid_w=1027.0,
            battery_w=-637.0,
            battery_soc=25.0,
        ),
        active_power_w=2400.0,
        now=NOW,
    )
    assert budget.valid is True
    assert budget.battery_discharge_w == 363.0
    assert budget.available_w == 1636.0
    assert budget.grid_import_w == 1027.0
    assert budget.base_load_w == 1082.0


def test_a14_measured_grid_ignores_appoint_while_charging() -> None:
    budget = compute_budget(
        EnergyConfig(
            mode=EnergyMode.GRID,
            margin_w=100.0,
            discharge_cap_w=1200.0,
        ),
        make_readings(
            solar_w=1880.0,
            load_w=2280.0,
            grid_w=-450.0,
            battery_w=947.0,
            battery_soc=34.0,
        ),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.battery_discharge_w == 0.0
    assert budget.available_w == 350.0


def test_a14_measured_grid_rest_battery_offers_full_cap() -> None:
    budget = compute_budget(
        EnergyConfig(
            mode=EnergyMode.GRID,
            margin_w=0.0,
            battery_use_cap=True,
            discharge_cap_w=1200.0,
        ),
        make_readings(
            solar_w=0.0,
            load_w=0.0,
            grid_w=0.0,
            battery_w=30.0,
            battery_soc=80.0,
        ),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.battery_discharge_w == 1200.0
    assert budget.available_w == 1200.0


def test_a14_measured_grid_without_use_cap_does_not_add_appoint() -> None:
    budget = compute_budget(
        EnergyConfig(
            mode=EnergyMode.GRID,
            margin_w=100.0,
            discharge_cap_w=5000.0,
        ),
        make_readings(
            solar_w=1000.0,
            load_w=2000.0,
            grid_w=500.0,
            battery_w=0.0,
            battery_soc=80.0,
        ),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.valid is True
    assert budget.battery_discharge_w == 0.0
    assert budget.available_w == -600.0


def test_a14_measured_grid_with_use_cap_adds_appoint() -> None:
    budget = compute_budget(
        EnergyConfig(
            mode=EnergyMode.GRID,
            margin_w=100.0,
            battery_use_cap=True,
            discharge_cap_w=5000.0,
        ),
        make_readings(
            solar_w=1000.0,
            load_w=2000.0,
            grid_w=500.0,
            battery_w=0.0,
            battery_soc=80.0,
        ),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.valid is True
    assert budget.battery_discharge_w == 5000.0
    assert budget.available_w == 4400.0


def test_a19_invalid_budget_keeps_valid_measured_load() -> None:
    budget = compute_budget(
        EnergyConfig(grid_max_w=4000.0),
        make_readings(solar_w=None, load_w=2500.0),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.valid is False
    assert budget.base_load_w == 2500.0


def test_a19_missing_or_invalid_solar_makes_budget_invalid() -> None:
    config = EnergyConfig()
    cases = [
        make_readings(solar_w=None),
        make_readings(solar_w=math.nan),
        make_readings(solar_w=math.inf),
        make_readings(solar_w=-1.0),
        make_readings(solar_w=MAX_POWER_W + 1),
        make_readings(solar_at=None),
        make_readings(solar_at=NOW - timedelta(seconds=31)),
        make_readings(solar_at=NOW + timedelta(seconds=1)),
    ]
    for readings in cases:
        budget = compute_budget(config, readings, active_power_w=0.0, now=NOW)
        assert budget.valid is False
        assert budget.reason is Reason.SENSORS_UNAVAILABLE
        assert budget.available_w == 0.0


def test_a19_missing_or_invalid_load_makes_budget_invalid() -> None:
    config = EnergyConfig()
    cases = [
        make_readings(load_w=None),
        make_readings(load_w=math.nan),
        make_readings(load_w=-1.0),
        make_readings(load_at=None),
        make_readings(load_at=NOW - timedelta(seconds=31)),
    ]
    for readings in cases:
        budget = compute_budget(config, readings, active_power_w=0.0, now=NOW)
        assert budget.valid is False
        assert budget.reason is Reason.SENSORS_UNAVAILABLE


def test_a19_measured_grid_missing_or_invalid_grid_is_invalid() -> None:
    config = EnergyConfig(mode=EnergyMode.GRID)
    cases = [
        make_readings(grid_w=None),
        make_readings(grid_w=math.nan),
        make_readings(grid_w=MAX_POWER_W + 1),
        make_readings(grid_w=-MAX_POWER_W - 1),
        make_readings(grid_at=None),
        make_readings(grid_at=NOW - timedelta(seconds=31)),
    ]
    for readings in cases:
        budget = compute_budget(config, readings, active_power_w=0.0, now=NOW)
        assert budget.valid is False
        assert budget.reason is Reason.SENSORS_UNAVAILABLE


def test_budget_carries_grid_max_and_fail_safe() -> None:
    budget = compute_budget(
        EnergyConfig(grid_max_w=5000.0, fail_safe=False),
        make_readings(),
        active_power_w=0.0,
        now=NOW,
    )
    assert budget.grid_max_w == 5000.0
    assert budget.fail_safe is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"mode": "estimated"},
        {"margin_w": -1.0},
        {"margin_w": math.nan},
        {"soc_min": -1.0},
        {"soc_min": 101.0},
        {"allow_discharge": 1},
        {"battery_use_cap": 1},
        {"discharge_cap_w": -1.0},
        {"discharge_cap_w": math.inf},
        {"charge_deadband_w": -1.0},
        {"charge_deadband_w": math.nan},
        {"grid_max_w": -1.0},
        {"grid_max_w": math.nan},
        {"fail_safe": "yes"},
        {"max_age_s": -1.0},
        {"max_age_s": MAX_DURATION_S + 1},
    ],
)
def test_config_values_are_validated(overrides: dict[str, object]) -> None:
    config = EnergyConfig(**overrides)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        compute_budget(config, make_readings(), active_power_w=0.0, now=NOW)


def test_invalid_input_types_and_now_raise() -> None:
    with pytest.raises(ValidationError):
        compute_budget("bad", make_readings(), active_power_w=0.0, now=NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        compute_budget(EnergyConfig(), "bad", active_power_w=0.0, now=NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        compute_budget(EnergyConfig(), make_readings(), active_power_w=-1.0, now=NOW)
    with pytest.raises(ValidationError):
        compute_budget(EnergyConfig(), make_readings(), active_power_w=math.nan, now=NOW)
    with pytest.raises(ValidationError):
        compute_budget(
            EnergyConfig(),
            make_readings(),
            active_power_w=0.0,
            now=datetime(2026, 1, 15, 12, 0),
        )


def test_validate_bool() -> None:
    assert validate_bool(True) is True
    assert validate_bool(False) is False
    for value in [1, "true", None]:
        with pytest.raises(ValidationError):
            validate_bool(value)
