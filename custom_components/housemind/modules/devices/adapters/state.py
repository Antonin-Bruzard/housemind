"""Persisted device state serialization (A32, S4, S14)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from ....core.validation import ValidationError
from ..logic import DeviceState, Override, RuntimeBucket, RuntimeSegment

_LOGGER = logging.getLogger(__name__)
_PARSE_ERRORS = (ValidationError, ValueError, TypeError)


def _parse_datetime(value: object, field_name: str) -> datetime:
    if not isinstance(value, str):
        raise ValidationError(f"{field_name} must be an ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValidationError(f"{field_name} must be an ISO timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValidationError(f"{field_name} must be timezone-aware")
    return parsed


def _parse_optional_datetime(value: object, field_name: str) -> datetime | None:
    if value is None:
        return None
    return _parse_datetime(value, field_name)


def serialize_device_state(
    state: DeviceState, override_until: datetime | None = None
) -> dict[str, Any]:
    """Serialize the persisted part of a DeviceState."""
    return {
        "runtime_24h_s": state.runtime_24h_s,
        "runtime_buckets": [
            {"minute": bucket.minute.isoformat(), "seconds": bucket.seconds}
            for bucket in state.runtime_buckets
        ],
        "segments": [segment.start.isoformat() for segment in state.runtime_segments],
        "override": state.override.value,
        "override_until": override_until.isoformat() if override_until is not None else None,
        "manual_grace_until": (
            state.manual_grace_until.isoformat() if state.manual_grace_until is not None else None
        ),
        "last_command_at": (
            state.last_command_at.isoformat() if state.last_command_at is not None else None
        ),
        "last_commanded_on": state.last_commanded_on,
    }


def parse_device_state_with_override(raw: object) -> tuple[DeviceState, datetime | None]:
    """Parse a persisted state and its bounded override expiry."""
    if not isinstance(raw, dict):
        raise ValidationError("device state must be a mapping")
    override_until = _parse_optional_datetime(raw.get("override_until"), "override_until")

    buckets_raw = raw.get("runtime_buckets", [])
    if not isinstance(buckets_raw, list):
        raise ValidationError("runtime_buckets must be a list")
    buckets: list[RuntimeBucket] = []
    for item in buckets_raw:
        if not isinstance(item, dict):
            raise ValidationError("runtime_buckets entries must be mappings")
        minute = _parse_datetime(item.get("minute"), "minute")
        seconds = item.get("seconds")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise ValidationError("bucket seconds must be a number")
        buckets.append(RuntimeBucket(minute=minute, seconds=float(seconds)))

    segments_raw = raw.get("segments", [])
    if not isinstance(segments_raw, list):
        raise ValidationError("segments must be a list")
    if len(segments_raw) > 1:
        raise ValidationError("at most one open segment may be persisted")
    segments: list[RuntimeSegment] = []
    for item in segments_raw:
        start = _parse_datetime(item, "segment start")
        segments.append(RuntimeSegment(start=start))

    override_raw = raw.get("override", Override.AUTO.value)
    if not isinstance(override_raw, str):
        raise ValidationError("override must be a string")
    try:
        override = Override(override_raw)
    except ValueError as error:
        raise ValidationError("override is not a known value") from error

    last_commanded_on = raw.get("last_commanded_on")
    if last_commanded_on is not None and not isinstance(last_commanded_on, bool):
        raise ValidationError("last_commanded_on must be a boolean or None")

    runtime_24h_s = raw.get("runtime_24h_s", 0.0)
    if isinstance(runtime_24h_s, bool) or not isinstance(runtime_24h_s, (int, float)):
        raise ValidationError("runtime_24h_s must be a number")

    state = DeviceState(
        is_on=bool(segments),
        runtime_24h_s=float(runtime_24h_s),
        runtime_buckets=tuple(buckets),
        runtime_segments=tuple(segments),
        override=override,
        manual_grace_until=_parse_optional_datetime(
            raw.get("manual_grace_until"), "manual_grace_until"
        ),
        last_command_at=_parse_optional_datetime(raw.get("last_command_at"), "last_command_at"),
        last_commanded_on=last_commanded_on,
    )
    return state, override_until


def parse_device_state(raw: object) -> DeviceState:
    """Parse a persisted device state; raise ValidationError on corrupt data."""
    return parse_device_state_with_override(raw)[0]


def load_persisted_states(
    keys: list[str], raw_devices: object
) -> tuple[dict[str, DeviceState], dict[str, datetime | None]]:
    """Load states and override expiries element by element (S4)."""
    states: dict[str, DeviceState] = {}
    overrides: dict[str, datetime | None] = {}
    if raw_devices is not None and not isinstance(raw_devices, dict):
        _LOGGER.warning("Resetting invalid device state section")
        raw_devices = {}
    raw_map: dict[str, Any] = raw_devices if isinstance(raw_devices, dict) else {}
    for key in keys:
        raw = raw_map.get(key)
        if raw is None:
            states[key] = DeviceState()
            overrides[key] = None
            continue
        try:
            state, override_until = parse_device_state_with_override(raw)
        except _PARSE_ERRORS:
            _LOGGER.warning("Resetting invalid persisted state for device key %s", key)
            states[key] = DeviceState()
            overrides[key] = None
            continue
        states[key] = state
        overrides[key] = override_until
    return states, overrides


def load_device_states(keys: list[str], raw_devices: object) -> dict[str, DeviceState]:
    """Load persisted states element by element, resetting invalid entries (S4)."""
    states, _overrides = load_persisted_states(keys, raw_devices)
    return states
