"""Action decision tests for the devices module (A8, A21)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.contract import Grant, Reason
from custom_components.housemind.core.validation import ValidationError
from custom_components.housemind.modules.devices.logic import (
    Action,
    DeviceConfig,
    DeviceState,
    decide_action,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def make_config(key: str = "water_heater") -> DeviceConfig:
    return DeviceConfig(key=key, entity_id="switch.fake_device", power_w=2000.0)


def make_grant(granted: bool, key: str = "water_heater") -> Grant:
    reason = Reason.OK if granted else Reason.INSUFFICIENT_POWER
    return Grant(key=key, granted=granted, reason=reason)


@pytest.mark.parametrize(
    ("granted", "is_on", "expected"),
    [
        (True, False, Action.TURN_ON),
        (True, True, Action.NONE),
        (False, True, Action.TURN_OFF),
        (False, False, Action.NONE),
    ],
)
def test_decide_action_follows_grant_and_observed_state(
    granted: bool, is_on: bool, expected: Action
) -> None:
    action = decide_action(make_config(), DeviceState(is_on=is_on), make_grant(granted), NOW)
    assert action is expected


@pytest.mark.parametrize(
    ("granted", "is_on"),
    [(True, False), (True, True), (False, True), (False, False)],
)
def test_manual_grace_blocks_every_action(granted: bool, is_on: bool) -> None:
    state = DeviceState(is_on=is_on, manual_grace_until=NOW + timedelta(seconds=1))
    assert decide_action(make_config(), state, make_grant(granted), NOW) is Action.NONE


def test_grace_end_instant_allows_actions() -> None:
    state = DeviceState(is_on=False, manual_grace_until=NOW)
    assert decide_action(make_config(), state, make_grant(True), NOW) is Action.TURN_ON


def test_decide_action_validates_arguments() -> None:
    config = make_config()
    state = DeviceState()
    grant = make_grant(True)
    with pytest.raises(ValidationError):
        decide_action("config", state, grant, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        decide_action(config, "state", grant, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        decide_action(config, state, "grant", NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        decide_action(
            config,
            state,
            Grant(key="water_heater", granted="yes", reason=Reason.OK),  # type: ignore[arg-type]
            NOW,
        )
    with pytest.raises(ValidationError):
        decide_action(config, state, make_grant(True, key="other"), NOW)
    with pytest.raises(ValidationError):
        decide_action(config, state, grant, datetime(2026, 1, 15, 12, 0))
