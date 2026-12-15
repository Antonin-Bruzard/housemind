"""Energy settings, sensor readings and off-peak detection tests."""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.housemind.core.budget import EnergyMode
from custom_components.housemind.ha.energy import (
    EnergySettings,
    is_valid_entity_id,
    offpeak_active,
    read_energy_snapshot,
)


def test_defaults_and_canonical_serialization() -> None:
    settings = EnergySettings.from_dict({})
    assert settings.config.mode is EnergyMode.ESTIMATED
    data = settings.to_dict()
    assert data["solar_power"] is None
    assert data["mode"] == "estimated"
    assert data["margin_w"] == 100.0
    assert data["max_age_s"] == 30.0
    assert EnergySettings.from_dict(data) == settings


def test_from_dict_accepts_full_valid_document() -> None:
    raw = {
        "solar_power": "sensor.example_solar",
        "load_power": "sensor.example_load",
        "grid_power": "sensor.example_grid",
        "battery_power": "sensor.example_battery",
        "battery_soc": "sensor.example_soc",
        "offpeak_entity": "schedule.example_offpeak",
        "mode": "grid",
        "margin_w": 50,
        "soc_min": 15,
        "allow_discharge": False,
        "battery_use_cap": True,
        "discharge_cap_w": 4000,
        "charge_deadband_w": 25,
        "grid_max_w": 9000,
        "fail_safe": False,
        "max_age_s": 60,
    }
    settings = EnergySettings.from_dict(raw)
    assert settings.solar_power == "sensor.example_solar"
    assert settings.offpeak_entity == "schedule.example_offpeak"
    assert settings.config.mode is EnergyMode.GRID
    assert settings.config.margin_w == 50.0
    assert settings.config.soc_min == 15.0
    assert settings.config.allow_discharge is False
    assert settings.config.battery_use_cap is True
    assert settings.config.discharge_cap_w == 4000.0
    assert settings.config.charge_deadband_w == 25.0
    assert settings.config.grid_max_w == 9000.0
    assert settings.config.fail_safe is False
    assert settings.config.max_age_s == 60.0
    assert settings.to_dict()["offpeak_entity"] == "schedule.example_offpeak"


def test_from_dict_falls_back_element_by_element(caplog: pytest.LogCaptureFixture) -> None:
    raw = {
        "solar_power": "switch.example_wrong_domain",
        "load_power": "sensor.example_load",
        "grid_power": 12,
        "battery_power": None,
        "battery_soc": "not-an-entity",
        "offpeak_entity": "sensor.example_not_tariff",
        "mode": "bogus",
        "margin_w": "nope",
        "soc_min": 120,
        "allow_discharge": "yes",
        "battery_use_cap": 1,
        "discharge_cap_w": float("inf"),
        "charge_deadband_w": -1,
        "grid_max_w": -5,
        "fail_safe": None,
        "max_age_s": 10**9,
    }
    with caplog.at_level(logging.WARNING, logger="custom_components.housemind.ha.energy"):
        settings = EnergySettings.from_dict(raw)
    assert settings.solar_power is None
    assert settings.load_power == "sensor.example_load"
    assert settings.grid_power is None
    assert settings.battery_soc is None
    assert settings.offpeak_entity is None
    assert settings.config.mode is EnergyMode.ESTIMATED
    assert settings.config.margin_w == 100.0
    assert settings.config.soc_min == 20.0
    assert settings.config.allow_discharge is True
    assert settings.config.battery_use_cap is False
    assert settings.config.discharge_cap_w == 5000.0
    assert settings.config.charge_deadband_w == 50.0
    assert settings.config.grid_max_w is None
    assert settings.config.fail_safe is True
    assert settings.config.max_age_s == 30.0
    assert len(caplog.records) >= 10


def test_from_dict_non_mapping_returns_defaults() -> None:
    assert EnergySettings.from_dict(["bad"]) == EnergySettings()
    assert EnergySettings.from_dict(None) == EnergySettings()


def test_entity_id_validation() -> None:
    assert is_valid_entity_id("sensor.example", {"sensor"})
    assert not is_valid_entity_id("switch.example", {"sensor"})
    assert not is_valid_entity_id("Sensor.example", {"sensor"})
    assert not is_valid_entity_id("sensor", {"sensor"})
    assert not is_valid_entity_id(12, {"sensor"})
    assert not is_valid_entity_id("sensor." + "a" * 300, {"sensor"})


async def test_read_energy_snapshot_unconfigured_sources_are_not_unavailable(
    hass: HomeAssistant,
) -> None:
    settings = EnergySettings()
    now = dt_util.utcnow()
    snapshot = read_energy_snapshot(hass, settings, now)
    assert snapshot.sources == {
        "solar_w": None,
        "load_w": None,
        "grid_w": None,
        "battery_w": None,
        "battery_soc": None,
    }
    assert snapshot.unavailable_sources == []


async def test_read_energy_snapshot_only_configured_sources_are_listed(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set("sensor.example_solar", "unavailable")
    hass.states.async_set("sensor.example_battery", "unavailable")
    settings = EnergySettings.from_dict(
        {
            "solar_power": "sensor.example_solar",
            "battery_power": "sensor.example_battery",
        }
    )
    now = dt_util.utcnow()
    snapshot = read_energy_snapshot(hass, settings, now)
    assert snapshot.sources == {
        "solar_w": None,
        "load_w": None,
        "grid_w": None,
        "battery_w": None,
        "battery_soc": None,
    }
    assert snapshot.unavailable_sources == ["solar", "battery"]


async def test_read_energy_snapshot_configured_battery_soc_only(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.example_soc", "unavailable")
    settings = EnergySettings.from_dict({"battery_soc": "sensor.example_soc"})
    now = dt_util.utcnow()
    snapshot = read_energy_snapshot(hass, settings, now)
    assert snapshot.sources["battery_w"] is None
    assert snapshot.sources["battery_soc"] is None
    assert snapshot.unavailable_sources == ["battery"]


async def test_read_energy_snapshot_fresh_values(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.example_solar", "1500.5")
    hass.states.async_set("sensor.example_load", "800")
    hass.states.async_set("sensor.example_grid", "120")
    hass.states.async_set("sensor.example_battery", "-400")
    hass.states.async_set("sensor.example_soc", "75")
    settings = EnergySettings.from_dict(
        {
            "solar_power": "sensor.example_solar",
            "load_power": "sensor.example_load",
            "grid_power": "sensor.example_grid",
            "battery_power": "sensor.example_battery",
            "battery_soc": "sensor.example_soc",
        }
    )
    now = dt_util.utcnow()
    snapshot = read_energy_snapshot(hass, settings, now)
    assert snapshot.readings.solar_w == 1500.5
    assert snapshot.readings.load_w == 800.0
    assert snapshot.readings.grid_w == 120.0
    assert snapshot.readings.battery_w == -400.0
    assert snapshot.readings.battery_soc == 75.0
    assert snapshot.readings.solar_at is not None
    assert snapshot.readings.load_at is not None
    assert snapshot.readings.grid_at is not None
    assert snapshot.readings.battery_w_at is not None
    assert snapshot.readings.battery_soc_at is not None
    assert snapshot.sources == {
        "solar_w": 1500.5,
        "load_w": 800.0,
        "grid_w": 120.0,
        "battery_w": -400.0,
        "battery_soc": 75.0,
    }
    assert snapshot.unavailable_sources == []


async def test_read_energy_snapshot_missing_and_invalid_values(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.example_solar", "unavailable")
    hass.states.async_set("sensor.example_load", "unknown")
    hass.states.async_set("sensor.example_grid", "not-a-number")
    hass.states.async_set("sensor.example_soc", "nan")
    settings = EnergySettings.from_dict(
        {
            "solar_power": "sensor.example_solar",
            "load_power": "sensor.example_load",
            "grid_power": "sensor.example_grid",
            "battery_soc": "sensor.example_soc",
        }
    )
    now = dt_util.utcnow()
    snapshot = read_energy_snapshot(hass, settings, now)
    assert snapshot.readings.solar_w is None
    assert snapshot.readings.load_w is None
    assert snapshot.readings.grid_w is None
    assert snapshot.readings.battery_w is None
    assert snapshot.readings.battery_soc is not None
    assert snapshot.readings.battery_soc != snapshot.readings.battery_soc
    assert all(value is None for value in snapshot.sources.values())
    assert snapshot.unavailable_sources == ["solar", "load", "grid", "battery"]


async def test_read_energy_snapshot_stale_readings(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.example_solar", "1500")
    hass.states.async_set("sensor.example_load", "800")
    settings = EnergySettings.from_dict(
        {
            "solar_power": "sensor.example_solar",
            "load_power": "sensor.example_load",
            "max_age_s": 10,
        }
    )
    now = dt_util.utcnow() + timedelta(seconds=60)
    snapshot = read_energy_snapshot(hass, settings, now)
    assert snapshot.readings.solar_w == 1500.0
    assert snapshot.readings.solar_at is not None
    assert snapshot.sources["solar_w"] is None
    assert snapshot.sources["load_w"] is None
    assert "solar" in snapshot.unavailable_sources
    assert "load" in snapshot.unavailable_sources


async def test_read_energy_snapshot_future_timestamp_is_rejected(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.example_solar", "1500")
    settings = EnergySettings.from_dict({"solar_power": "sensor.example_solar"})
    now = dt_util.utcnow() - timedelta(seconds=60)
    snapshot = read_energy_snapshot(hass, settings, now)
    assert snapshot.sources["solar_w"] is None


async def test_offpeak_active_variants(hass: HomeAssistant) -> None:
    assert offpeak_active(hass, EnergySettings()) is False
    hass.states.async_set("binary_sensor.example_offpeak", "on")
    hass.states.async_set("input_boolean.example_offpeak", "off")
    hass.states.async_set("schedule.example_offpeak", "unavailable")
    assert offpeak_active(hass, EnergySettings(offpeak_entity="binary_sensor.example_offpeak"))
    assert not offpeak_active(hass, EnergySettings(offpeak_entity="input_boolean.example_offpeak"))
    assert not offpeak_active(hass, EnergySettings(offpeak_entity="schedule.example_offpeak"))
    assert not offpeak_active(hass, EnergySettings(offpeak_entity="sensor.example_missing"))


async def test_stable_sensor_uses_last_reported_when_still_fresh(
    hass: HomeAssistant, freezer
) -> None:
    start = dt_util.utcnow()
    hass.states.async_set("sensor.example_solar", "1500")
    hass.states.async_set("sensor.example_load", "500")
    first = hass.states.get("sensor.example_solar")
    assert first is not None
    assert first.last_updated == first.last_reported == start

    report_time = start + timedelta(seconds=60)
    freezer.move_to(report_time)
    hass.states.async_set("sensor.example_solar", "1500")
    hass.states.async_set("sensor.example_load", "500")
    stable = hass.states.get("sensor.example_solar")
    assert stable is not None
    assert stable.last_updated == start
    assert stable.last_reported == report_time

    settings = EnergySettings.from_dict(
        {
            "solar_power": "sensor.example_solar",
            "load_power": "sensor.example_load",
            "max_age_s": 30,
        }
    )
    snapshot = read_energy_snapshot(hass, settings, report_time)
    assert snapshot.readings.solar_at == report_time
    assert snapshot.readings.load_at == report_time
    assert snapshot.sources["solar_w"] == 1500.0
    assert snapshot.sources["load_w"] == 500.0
    assert "solar" not in snapshot.unavailable_sources
    assert "load" not in snapshot.unavailable_sources
