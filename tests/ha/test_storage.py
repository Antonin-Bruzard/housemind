"""Storage, versioning, migration and delayed-write tests (A32, S4)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from custom_components.housemind.ha.storage import (
    CONFIG_SAVE_DELAY_S,
    CONFIG_STORE_KEY,
    CONFIG_VERSION,
    STATE_SAVE_DELAY_S,
    STATE_STORE_KEY,
    STATE_VERSION,
    HousemindStorage,
)


def _put(hass_storage: dict[str, Any], key: str, version: int, data: Any) -> None:
    hass_storage[key] = {
        "version": version,
        "minor_version": 1,
        "key": key,
        "data": data,
    }


async def test_empty_stores_load_defaults(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    del hass_storage
    storage = HousemindStorage(hass)
    await storage.async_load()
    assert storage.config == {"energy": {}, "modules": {}}
    assert storage.state == {"devices": {}}


async def test_config_v1_to_v2_migration(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    _put(
        hass_storage,
        CONFIG_STORE_KEY,
        1,
        {
            "energy": {"margin_w": 50},
            "devices": [
                {
                    "key": "device_1",
                    "name": "Device 1",
                    "entity_id": "switch.device_1",
                    "power_w": 1200,
                }
            ],
        },
    )
    storage = HousemindStorage(hass)
    await storage.async_load()
    assert storage.config["energy"] == {"margin_w": 50}
    section = storage.config["modules"]["devices"]["devices"]
    assert section["device_1"]["name"] == "Device 1"
    assert section["device_1"]["entity_id"] == "switch.device_1"
    assert "key" not in section["device_1"]
    assert hass_storage[CONFIG_STORE_KEY]["version"] == CONFIG_VERSION


async def test_config_migration_handles_legacy_dict_and_missing_sections(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    _put(
        hass_storage,
        CONFIG_STORE_KEY,
        1,
        {"devices": {"device_2": {"name": "Device 2"}}},
    )
    storage = HousemindStorage(hass)
    await storage.async_load()
    assert "device_2" in storage.config["modules"]["devices"]["devices"]
    assert storage.config["energy"] == {}


async def test_config_migration_handles_corrupt_legacy_data(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    _put(hass_storage, CONFIG_STORE_KEY, 1, ["bad"])
    storage = HousemindStorage(hass)
    await storage.async_load()
    assert storage.config == {"energy": {}, "modules": {}}


async def test_state_v1_to_v2_migration(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    _put(
        hass_storage,
        STATE_STORE_KEY,
        1,
        {"states": {"device_1": {"runtime_24h_s": 42.0}}},
    )
    storage = HousemindStorage(hass)
    await storage.async_load()
    assert storage.state["devices"]["device_1"]["runtime_24h_s"] == 42.0
    assert hass_storage[STATE_STORE_KEY]["version"] == STATE_VERSION


async def test_state_migration_handles_corrupt_legacy_data(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    _put(hass_storage, STATE_STORE_KEY, 1, {"states": ["bad"]})
    storage = HousemindStorage(hass)
    await storage.async_load()
    assert storage.state["devices"] == {}


async def test_invalid_sections_are_reset_with_warning(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _put(hass_storage, CONFIG_STORE_KEY, CONFIG_VERSION, {"energy": [], "modules": []})
    _put(hass_storage, STATE_STORE_KEY, STATE_VERSION, {"devices": []})
    with caplog.at_level(logging.WARNING, logger="custom_components.housemind.ha.storage"):
        storage = HousemindStorage(hass)
        await storage.async_load()
    assert storage.config == {"energy": {}, "modules": {}}
    assert storage.state == {"devices": {}}
    messages = [record.message for record in caplog.records]
    assert "Resetting invalid energy configuration section" in messages
    assert "Resetting invalid modules configuration section" in messages
    assert "Resetting invalid device state section" in messages


async def test_delayed_writes_and_flush(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[float, Any]] = []

    def fake_delay_save(self: Any, data_func: Any, delay: float) -> None:
        del self
        calls.append((delay, data_func()))

    monkeypatch.setattr(Store, "async_delay_save", fake_delay_save)
    storage = HousemindStorage(hass)
    await storage.async_load()
    storage.config["energy"]["margin_w"] = 42
    storage.state["devices"]["device_1"] = {"runtime_24h_s": 3.0}
    storage.async_delay_save_config()
    storage.async_delay_save_state()
    assert calls[0] == (CONFIG_SAVE_DELAY_S, {"energy": {"margin_w": 42}, "modules": {}})
    assert calls[1] == (
        STATE_SAVE_DELAY_S,
        {"devices": {"device_1": {"runtime_24h_s": 3.0}}},
    )
    await storage.async_flush()
    assert hass_storage[CONFIG_STORE_KEY]["data"]["energy"]["margin_w"] == 42
    assert hass_storage[STATE_STORE_KEY]["data"]["devices"]["device_1"]["runtime_24h_s"] == 3.0
