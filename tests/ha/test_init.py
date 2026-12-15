"""Setup, unload and reload tests for the config entry."""

from __future__ import annotations

import logging

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.housemind as housemind
from custom_components.housemind import async_setup_entry, async_unload_entry
from custom_components.housemind.const import DOMAIN
from custom_components.housemind.ha.modules import MODULES
from tests.fake_module import FakeModule


async def test_setup_unload_and_reload(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.arbiter is not None
    assert [module.module_id for module in entry.runtime_data.modules] == ["devices"]

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_does_not_warn_or_error(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)

    with caplog.at_level(logging.WARNING, logger="custom_components.housemind"):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    records = [r for r in caplog.records if r.name.startswith("custom_components.housemind")]
    assert records == []


async def test_setup_and_unload_drive_registered_modules(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[FakeModule] = []

    class TrackingModule(FakeModule):
        def __init__(self) -> None:
            super().__init__("fake")
            created.append(self)

    monkeypatch.setattr(housemind, "MODULES", [TrackingModule])
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(created) == 1
    module = created[0]
    assert module.setup_calls == 1
    assert module.setup_hosts == [hass]
    assert entry.runtime_data.modules == [module]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert module.unload_calls == 1


async def test_direct_setup_and_unload_entry(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await async_setup_entry(hass, entry)
    assert await async_unload_entry(hass, entry)
    assert [module.__name__ for module in MODULES] == ["DevicesModule"]


async def test_setup_rolls_back_started_modules_on_error(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    created: list[FakeModule] = []

    class FirstModule(FakeModule):
        def __init__(self) -> None:
            super().__init__("first")
            created.append(self)

    class FailingModule(FakeModule):
        def __init__(self) -> None:
            super().__init__("failing", fail_setup=True)
            created.append(self)

    monkeypatch.setattr(housemind, "MODULES", [FirstModule, FailingModule])
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)

    with caplog.at_level(logging.ERROR):
        assert await async_setup_entry(hass, entry) is False

    first, failing = created
    assert first.setup_calls == 1
    assert first.unload_calls == 1
    assert failing.setup_calls == 1
    assert failing.unload_calls == 0
    assert any("rolling back" in record.message for record in caplog.records)


async def test_setup_rollback_unload_error_is_logged(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    created: list[FakeModule] = []

    class BrokenRollback(FakeModule):
        def __init__(self) -> None:
            super().__init__("rollback", fail_unload=True)
            created.append(self)

    class FailingModule(FakeModule):
        def __init__(self) -> None:
            super().__init__("failing", fail_setup=True)

    monkeypatch.setattr(housemind, "MODULES", [BrokenRollback, FailingModule])
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)

    with caplog.at_level(logging.ERROR):
        assert await async_setup_entry(hass, entry) is False

    assert created[0].unload_calls == 1
    assert any("rollback" in record.message for record in caplog.records)


async def test_unload_continues_after_module_error(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    created: list[FakeModule] = []

    class FailingUnload(FakeModule):
        def __init__(self) -> None:
            super().__init__("failing", fail_unload=True)
            created.append(self)

    class Healthy(FakeModule):
        def __init__(self) -> None:
            super().__init__("healthy")
            created.append(self)

    monkeypatch.setattr(housemind, "MODULES", [FailingUnload, Healthy])
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await async_setup_entry(hass, entry)

    with caplog.at_level(logging.ERROR):
        assert await async_unload_entry(hass, entry) is True

    failing, healthy = created
    assert failing.unload_calls == 1
    assert healthy.unload_calls == 1
    assert any("failed to unload" in record.message for record in caplog.records)


async def test_failed_setup_through_config_entries(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FailingModule(FakeModule):
        def __init__(self) -> None:
            super().__init__("failing", fail_setup=True)

    monkeypatch.setattr(housemind, "MODULES", [FailingModule])
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id) is False
    await hass.async_block_till_done()
    assert entry.state is not ConfigEntryState.LOADED
