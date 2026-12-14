"""Manual action detection tests for the devices module (EP parity)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.housemind.core.validation import ValidationError
from custom_components.housemind.modules.devices.logic import (
    COMMAND_SETTLE_S,
    COMMAND_SETTLE_SLACK_S,
    DeviceConfig,
    DeviceState,
    RuntimeSegment,
    detect_manual_action,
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


def make_config(**overrides: object) -> DeviceConfig:
    values: dict[str, object] = {
        "key": "water_heater",
        "entity_id": "switch.fake_device",
        "power_w": 2000.0,
        "manual_grace_s": 900,
    }
    values.update(overrides)
    return DeviceConfig(**values)  # type: ignore[arg-type]


def test_first_observation_never_triggers_grace() -> None:
    state = DeviceState(is_on=False, last_change_at=None)
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result == state
    assert result.manual_grace_until is None


def test_unchanged_observation_never_triggers_grace() -> None:
    state = on_state()
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result == state


def test_uncommanded_change_opens_grace() -> None:
    state = DeviceState(is_on=False, last_change_at=NOW - timedelta(minutes=5))
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result.manual_grace_until == NOW + timedelta(seconds=900)


def test_uncommanded_switch_off_opens_grace() -> None:
    state = on_state()
    result = detect_manual_action(make_config(), state, False, NOW)
    assert result.manual_grace_until == NOW + timedelta(seconds=900)


def test_recent_matching_command_is_not_manual() -> None:
    state = on_state(
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=NOW - timedelta(seconds=10),
        last_commanded_on=False,
    )
    result = detect_manual_action(make_config(), state, False, NOW)
    assert result == state


def test_recent_mismatching_command_is_manual() -> None:
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=NOW - timedelta(seconds=10),
        last_commanded_on=False,
    )
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result.manual_grace_until == NOW + timedelta(seconds=900)


def test_command_at_settle_limit_is_still_ours() -> None:
    elapsed = COMMAND_SETTLE_S + COMMAND_SETTLE_SLACK_S
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=NOW - timedelta(seconds=elapsed),
        last_commanded_on=True,
    )
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result == state


def test_expired_command_is_manual() -> None:
    elapsed = COMMAND_SETTLE_S + COMMAND_SETTLE_SLACK_S + 1
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=NOW - timedelta(seconds=elapsed),
        last_commanded_on=True,
    )
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result.manual_grace_until == NOW + timedelta(seconds=900)


def test_future_command_timestamp_is_manual() -> None:
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=NOW + timedelta(seconds=1),
        last_commanded_on=True,
    )
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result.manual_grace_until == NOW + timedelta(seconds=900)


@pytest.mark.parametrize(
    ("command_at", "commanded_on"),
    [
        (None, True),
        (NOW - timedelta(seconds=1), None),
        (None, None),
    ],
)
def test_missing_command_tracking_is_manual(
    command_at: datetime | None, commanded_on: bool | None
) -> None:
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        last_command_at=command_at,
        last_commanded_on=commanded_on,
    )
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result.manual_grace_until == NOW + timedelta(seconds=900)


def test_zero_grace_disables_manual_detection() -> None:
    state = DeviceState(is_on=False, last_change_at=NOW - timedelta(minutes=5))
    result = detect_manual_action(make_config(manual_grace_s=0), state, True, NOW)
    assert result == state


def test_new_manual_action_extends_grace() -> None:
    state = DeviceState(
        is_on=False,
        last_change_at=NOW - timedelta(minutes=5),
        manual_grace_until=NOW + timedelta(seconds=100),
    )
    result = detect_manual_action(make_config(), state, True, NOW)
    assert result.manual_grace_until == NOW + timedelta(seconds=900)


def test_detect_manual_action_validates_arguments() -> None:
    config = make_config()
    state = DeviceState()
    with pytest.raises(ValidationError):
        detect_manual_action("config", state, True, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        detect_manual_action(config, "state", True, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        detect_manual_action(config, state, 1, NOW)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        detect_manual_action(config, state, True, datetime(2026, 1, 15, 12, 0))
