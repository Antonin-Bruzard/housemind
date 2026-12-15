"""Static registration of the optional release-built Lovelace card (A40)."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from ..const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CARD_URL_PATH = "/housemind_static/housemind-card.js"
CARD_FILE_NAME = "housemind-card.js"
_CARD_REGISTERED_KEY = f"{DOMAIN}_card_registered"


def card_path() -> Path:
    """Return the expected path of the release-built card bundle."""
    return Path(__file__).resolve().parent.parent / "frontend" / CARD_FILE_NAME


async def async_register_card(hass: HomeAssistant, path: Path | None = None) -> bool:
    """Register the card bundle as a static path only when the file exists.

    The bundle is built at release time and never committed (A40). No Lovelace
    resource is created automatically.
    """
    if hass.data.get(_CARD_REGISTERED_KEY):
        return False
    bundle = path if path is not None else card_path()
    if not bundle.is_file():
        return False
    if hass.http is None:
        _LOGGER.warning("HTTP component unavailable, card bundle not served")
        return False
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL_PATH, str(bundle), False)]
    )
    hass.data[_CARD_REGISTERED_KEY] = True
    return True
