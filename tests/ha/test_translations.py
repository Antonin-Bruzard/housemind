"""Translation parity and reason code coverage tests (A10, A38)."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.housemind.core.contract import Reason

TRANSLATIONS = (
    Path(__file__).resolve().parents[2] / "custom_components" / "housemind" / "translations"
)
STRINGS = TRANSLATIONS.parent / "strings.json"


def _load(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def _flatten(data: dict[str, object], prefix: str = "") -> dict[str, object]:
    flat: dict[str, object] = {}
    for key, value in data.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten(value, full))
        else:
            flat[full] = value
    return flat


def test_english_translation_matches_strings() -> None:
    assert _load(STRINGS) == _load(TRANSLATIONS / "en.json")


def test_english_and_french_have_same_keys() -> None:
    en = _flatten(_load(TRANSLATIONS / "en.json"))
    fr = _flatten(_load(TRANSLATIONS / "fr.json"))
    assert en.keys() == fr.keys()
    assert all(isinstance(value, str) and value for value in en.values())
    assert all(isinstance(value, str) and value for value in fr.values())


def test_every_reason_code_is_translated() -> None:
    en = _load(TRANSLATIONS / "en.json")
    fr = _load(TRANSLATIONS / "fr.json")
    for reason in Reason:
        key = f"reason_{reason.value}"
        assert key in en["common"]
        assert key in fr["common"]
        assert reason.value in en["entity"]["sensor"]["decision"]["state"]
        assert reason.value in fr["entity"]["sensor"]["decision"]["state"]


def test_entity_translations_cover_every_entity_and_option() -> None:
    en = _load(TRANSLATIONS / "en.json")
    fr = _load(TRANSLATIONS / "fr.json")
    for suffix in ("available_power", "base_load", "grid_import", "plan"):
        assert en["entity"]["sensor"][suffix]["name"]
        assert fr["entity"]["sensor"][suffix]["name"]
    for suffix in ("granted_power", "runtime_today", "decision"):
        assert en["entity"]["sensor"][suffix]["name"]
        assert fr["entity"]["sensor"][suffix]["name"]
    assert en["entity"]["select"]["force"]["name"]
    assert fr["entity"]["select"]["force"]["name"]
    for option in ("auto", "on", "off"):
        assert en["entity"]["select"]["force"]["state"][option]
        assert fr["entity"]["select"]["force"]["state"][option]
    assert en["device"]["core"]["name"] == "House Mind"
    assert fr["device"]["core"]["name"] == "House Mind"
