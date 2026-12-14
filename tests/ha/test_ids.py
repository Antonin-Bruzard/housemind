"""Entity identifier tests (A33)."""

from __future__ import annotations

import re

import pytest

from custom_components.housemind.ha import ids


def test_core_suffix_list_is_guarded() -> None:
    assert ids.CORE_SUFFIXES == {
        "available_power",
        "base_load",
        "grid_import",
        "plan",
    }


def test_device_suffix_list_is_guarded() -> None:
    assert ids.DEVICE_SUFFIXES == {
        "granted_power",
        "runtime_today",
        "decision",
        "force",
    }
    assert ids.MODULE_SUFFIXES == {"devices": ids.DEVICE_SUFFIXES}


def test_unique_ids_follow_the_contract() -> None:
    assert ids.energy_unique_id("plan") == "housemind_energy_plan"
    assert (
        ids.device_unique_id("abc123", "granted_power") == "housemind_devices_abc123_granted_power"
    )
    assert ids.module_unique_id("devices", "abc123", "force") == ("housemind_devices_abc123_force")
    assert ids.device_unique_ids("abc123") == (
        "housemind_devices_abc123_decision",
        "housemind_devices_abc123_force",
        "housemind_devices_abc123_granted_power",
        "housemind_devices_abc123_runtime_today",
    )


def test_invalid_suffix_module_or_key_is_rejected() -> None:
    with pytest.raises(ValueError):
        ids.energy_unique_id("unknown")
    with pytest.raises(ValueError):
        ids.device_unique_id("abc", "unknown")
    with pytest.raises(ValueError):
        ids.module_unique_id("rooms", "abc", "force")
    with pytest.raises(ValueError):
        ids.device_unique_id("Bad-Key", "force")
    with pytest.raises(ValueError):
        ids.device_unique_id("", "force")


def test_generated_key_is_opaque_and_unique() -> None:
    keys = {ids.generate_key() for _ in range(20)}
    assert len(keys) == 20
    for key in keys:
        assert re.fullmatch(r"[0-9a-f]{16}", key)
