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
    Override,
    RuntimeSegment,
    decide_action,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def on_state(**overrides: object) -> DeviceState:
    values: dict[str, object] = {
        "is_on": True,
        "last_change_at": NOW - timedelta(minutes=5),
        "runtime_segments": (RuntimeSegment(NOW - timedelta(minutes=5), None),),
    }
    values.update(overrides)
    return DeviceState(**values)  # type: ignore[arg-type]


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
    state = on_state() if is_on else DeviceState()
    action = decide_action(make_config(), state, make_grant(granted), NOW)
    assert action is expected


@pytest.mark.parametrize(
    ("granted", "is_on"),
    [(True, False), (True, True), (False, True), (False, False)],
)
def test_manual_grace_blocks_every_action(granted: bool, is_on: bool) -> None:
    state = (
        on_state(manual_grace_until=NOW + timedelta(seconds=1))
        if is_on
        else DeviceState(is_on=False, manual_grace_until=NOW + timedelta(seconds=1))
    )
    assert decide_action(make_config(), state, make_grant(granted), NOW) is Action.NONE


def test_grace_end_instant_allows_actions() -> None:
    state = DeviceState(is_on=False, manual_grace_until=NOW)
    assert decide_action(make_config(), state, make_grant(True), NOW) is Action.TURN_ON


@pytest.mark.parametrize(
    ("override", "is_on", "expected"),
    [
        (Override.ON, False, Action.TURN_ON),
        (Override.ON, True, Action.NONE),
        (Override.OFF, True, Action.TURN_OFF),
        (Override.OFF, False, Action.NONE),
    ],
)
def test_manual_force_wins_during_grace(override: Override, is_on: bool, expected: Action) -> None:
    state = (
        on_state(override=override, manual_grace_until=NOW + timedelta(seconds=600))
        if is_on
        else DeviceState(
            is_on=False,
            override=override,
            manual_grace_until=NOW + timedelta(seconds=600),
        )
    )
    assert decide_action(make_config(), state, make_grant(not is_on), NOW) is expected


@pytest.mark.parametrize(
    ("is_on", "expected"),
    [
        (True, Action.TURN_OFF),
        (False, Action.NONE),
    ],
)
def test_manual_force_on_respects_grid_limit(is_on: bool, expected: Action) -> None:
    state = on_state(override=Override.ON) if is_on else DeviceState(override=Override.ON)
    grant = Grant(key="water_heater", granted=False, reason=Reason.GRID_LIMIT)
    assert decide_action(make_config(), state, grant, NOW) is expected


def test_fail_safe_stop_cuts_during_grace() -> None:
    state = on_state(
        manual_grace_until=NOW + timedelta(seconds=600),
    )
    grant = Grant(key="water_heater", granted=False, reason=Reason.SENSORS_UNAVAILABLE)
    assert decide_action(make_config(), state, grant, NOW) is Action.TURN_OFF


def test_fail_safe_stop_preserves_manual_force_on() -> None:
    state = on_state(
        override=Override.ON,
        manual_grace_until=NOW + timedelta(seconds=600),
    )
    grant = Grant(key="water_heater", granted=False, reason=Reason.SENSORS_UNAVAILABLE)
    assert decide_action(make_config(), state, grant, NOW) is Action.NONE


def test_non_fail_safe_refusal_keeps_grace() -> None:
    state = on_state(
        manual_grace_until=NOW + timedelta(seconds=600),
    )
    grant = Grant(key="water_heater", granted=False, reason=Reason.INSUFFICIENT_POWER)
    assert decide_action(make_config(), state, grant, NOW) is Action.NONE


def test_recent_command_is_not_resent_on_next_cycle() -> None:
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=NOW,
        last_commanded_on=True,
    )
    assert decide_action(make_config(), state, make_grant(True), NOW) is Action.NONE
    later = NOW + timedelta(seconds=5)
    assert decide_action(make_config(), state, make_grant(True), later) is Action.NONE


def test_new_command_allowed_after_settle_window() -> None:
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=NOW,
        last_commanded_on=True,
    )
    after = NOW + timedelta(seconds=30)
    assert decide_action(make_config(), state, make_grant(True), after) is Action.TURN_ON


def test_recent_command_blocks_opposite_command_during_settle() -> None:
    state = on_state(
        last_command_at=NOW,
        last_commanded_on=True,
    )
    assert (
        decide_action(make_config(), state, make_grant(False), NOW + timedelta(seconds=10))
        is Action.NONE
    )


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
