"""Parity scenarios replayed against House Mind core and devices logic (A46)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.parity.replayer import EXPECTED_DIR, SCENARIOS_DIR, load_scenario, replay

SCENARIO_PATHS = sorted(SCENARIOS_DIR.glob("*.json"))


def _ep_decisions(name: str) -> list[dict[str, bool]]:
    expected = json.loads((EXPECTED_DIR / name).read_text(encoding="utf-8"))
    return [step["decisions"] for step in expected["steps"]]


def test_at_least_fifteen_scenarios() -> None:
    assert len(SCENARIO_PATHS) >= 15
    names = [load_scenario(path)["name"] for path in SCENARIO_PATHS]
    assert len(names) == len(set(names))
    for path in SCENARIO_PATHS:
        assert (EXPECTED_DIR / path.name).is_file(), f"missing expected output for {path.name}"


@pytest.mark.parametrize(
    "path",
    SCENARIO_PATHS,
    ids=[path.stem for path in SCENARIO_PATHS],
)
def test_scenario_parity(path: Path) -> None:
    scenario = load_scenario(path)
    ep_decisions = _ep_decisions(path.name)
    assert len(ep_decisions) == len(scenario["steps"])
    hm_decisions = replay(scenario)
    parity = scenario["parity"]
    if parity["status"] == "identical":
        assert hm_decisions == ep_decisions
        return
    assert parity["status"] == "deviation"
    assert parity["adr"] == "ADR-040"
    assert hm_decisions == parity["hm_expected"]
    assert hm_decisions != ep_decisions


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("settle_s", 10.0),
        ("hc_boost", False),
        ("hc_ignore_min_times", False),
        ("battery_charge_positive", False),
        ("charge_deadband_w", 20.0),
    ],
)
def test_replayer_rejects_unsupported_settings(key: str, value: object) -> None:
    scenario = copy.deepcopy(load_scenario(SCENARIO_PATHS[0]))
    scenario["settings"][key] = value
    with pytest.raises(ValueError):
        replay(scenario)


def test_replayer_rejects_unknown_setting() -> None:
    scenario = copy.deepcopy(load_scenario(SCENARIO_PATHS[0]))
    scenario["settings"]["unknown_option"] = True
    with pytest.raises(ValueError):
        replay(scenario)
