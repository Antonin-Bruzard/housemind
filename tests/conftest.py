"""Shared fixtures for House Mind tests."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Allow loading custom_components.housemind in tests."""
    yield


@pytest.fixture(autouse=True)
def auto_mock_storage(hass_storage):
    """Keep House Mind stores in memory and isolated per test."""
    yield
