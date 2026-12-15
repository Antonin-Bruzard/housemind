"""Stable identifiers for House Mind entities (A33).

This module is the only generator of ``unique_id`` values. The suffix lists
are part of the public contract and are guarded by tests: changing one needs an
ADR and an entity registry migration.
"""

from __future__ import annotations

import re
import secrets

_KEY_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")

CORE_SUFFIXES: frozenset[str] = frozenset(
    {
        "available_power",
        "base_load",
        "grid_import",
        "plan",
    }
)

DEVICE_SUFFIXES: frozenset[str] = frozenset(
    {
        "granted_power",
        "runtime_today",
        "decision",
        "force",
    }
)

MODULE_SUFFIXES: dict[str, frozenset[str]] = {
    "devices": DEVICE_SUFFIXES,
}


def _validate_suffix(suffix: str, allowed: frozenset[str]) -> str:
    if not isinstance(suffix, str) or suffix not in allowed:
        raise ValueError(f"unknown entity suffix: {suffix!r}")
    return suffix


def _validate_key(key: str) -> str:
    if not isinstance(key, str) or not _KEY_PATTERN.fullmatch(key):
        raise ValueError("key must be an opaque identifier matching [a-z0-9_]{1,64}")
    return key


def energy_unique_id(suffix: str) -> str:
    """Return the unique_id of a core energy entity."""
    checked = _validate_suffix(suffix, CORE_SUFFIXES)
    return f"housemind_energy_{checked}"


def module_unique_id(module: str, key: str, suffix: str) -> str:
    """Return the unique_id of a consumer entity."""
    if not isinstance(module, str) or module not in MODULE_SUFFIXES:
        raise ValueError(f"unknown module: {module!r}")
    checked = _validate_suffix(suffix, MODULE_SUFFIXES[module])
    checked_key = _validate_key(key)
    return f"housemind_{module}_{checked_key}_{checked}"


def device_unique_id(key: str, suffix: str) -> str:
    """Return the unique_id of a devices module entity."""
    return module_unique_id("devices", key, suffix)


def device_unique_ids(key: str) -> tuple[str, ...]:
    """Return every unique_id owned by one device key."""
    return tuple(device_unique_id(key, suffix) for suffix in sorted(DEVICE_SUFFIXES))


def generate_key() -> str:
    """Generate an opaque device key (never derived from a name, A33)."""
    return secrets.token_hex(8)
