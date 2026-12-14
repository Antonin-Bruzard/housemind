"""Pure logic for the devices module."""

from __future__ import annotations

from .models import (
    MAX_RUNTIME_BUCKETS,
    RUNTIME_WINDOW_S,
    Action,
    DeviceConfig,
    DeviceState,
    Override,
    RuntimeBucket,
    RuntimeSegment,
)
from .rules import (
    COMMAND_SETTLE_S,
    COMMAND_SETTLE_SLACK_S,
    MODULE_ID,
    build_demand,
    decide_action,
    deficit_s,
    detect_manual_action,
    update_runtime,
)

__all__ = [
    "COMMAND_SETTLE_S",
    "COMMAND_SETTLE_SLACK_S",
    "MAX_RUNTIME_BUCKETS",
    "MODULE_ID",
    "RUNTIME_WINDOW_S",
    "Action",
    "DeviceConfig",
    "DeviceState",
    "Override",
    "RuntimeBucket",
    "RuntimeSegment",
    "build_demand",
    "decide_action",
    "deficit_s",
    "detect_manual_action",
    "update_runtime",
]
