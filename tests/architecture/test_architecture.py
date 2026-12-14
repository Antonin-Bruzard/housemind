"""Architecture tests (A2, A3, A4, A5, A33)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

COMPONENT = Path(__file__).resolve().parents[2] / "custom_components" / "housemind"
REPO = Path(__file__).resolve().parents[2]

FORBIDDEN_IMPORTS = ("homeassistant", "voluptuous")
IMPLEMENTATION_PARTS = ("core", "modules")
ENTITY_ID_PATTERN = re.compile(
    r"^(sensor|binary_sensor|switch|select|number|climate|person|schedule)\.[a-z0-9_]+$"
)


def _python_files() -> list[Path]:
    return sorted(COMPONENT.rglob("*.py"))


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package_parts = list(path.relative_to(COMPONENT).with_suffix("").parts[:-1])
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package_parts[: len(package_parts) - node.level + 1]
                prefix = ".".join(base)
                module = f"{prefix}.{node.module}" if node.module else prefix
            else:
                module = node.module or ""
            imported.append(module)
            imported.extend(f"{module}.{alias.name}" for alias in node.names)
    return imported


def _is_logic_file(path: Path) -> bool:
    parts = path.relative_to(COMPONENT).parts
    return len(parts) >= 4 and parts[0] == "modules" and parts[2] == "logic"


def _is_core_file(path: Path) -> bool:
    return path.relative_to(COMPONENT).parts[0] == "core"


def test_core_and_module_logic_do_not_import_homeassistant() -> None:
    checked = 0
    for path in _python_files():
        if not (_is_core_file(path) or _is_logic_file(path)):
            continue
        checked += 1
        for module in _imported_modules(path):
            assert not module.startswith(("homeassistant", "voluptuous")), (
                f"{path} imports {module}"
            )
            assert ".adapters" not in module
            assert not module.startswith("custom_components.housemind.ha")
            assert not module.startswith("housemind.ha")
    assert checked > 0


def test_module_logic_only_imports_contract_and_validation_from_core() -> None:
    for path in _python_files():
        if not _is_logic_file(path):
            continue
        for module in _imported_modules(path):
            if module.endswith("core.allocator") or module.endswith(".allocator"):
                raise AssertionError(f"{path} imports the allocator")
            if ".core" in module and not (
                module.endswith("core.contract") or module.endswith("core.validation")
            ):
                raise AssertionError(f"{path} imports {module}")


def test_modules_do_not_import_each_other() -> None:
    for path in _python_files():
        parts = path.relative_to(COMPONENT).parts
        if len(parts) < 2 or parts[0] != "modules":
            continue
        own_module = parts[1]
        for module in _imported_modules(path):
            match = re.search(r"(?:^|\.)modules\.([a-z0-9_]+)", module)
            if match and match.group(1) != own_module:
                raise AssertionError(f"{path} imports module {match.group(1)}")


def test_core_does_not_import_modules_or_name_them() -> None:
    for path in _python_files():
        if not _is_core_file(path):
            continue
        for module in _imported_modules(path):
            assert "modules" not in module, f"{path} imports {module}"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in {
                    "devices",
                    "rooms",
                    "energy" + "_priority",
                    "room" + "mind",
                }:
                    raise AssertionError(f"{path} mentions module {node.value}")


def test_no_legacy_names_outside_provenance_and_license() -> None:
    legacy = ("room" + "mind", "energy" + "_priority")
    allowed = {
        "PROVENANCE.md",
        "LICENSE",
        "README.md",
        "README.fr.md",
        "CHANGELOG.md",
        "ARCHITECTURE.md",
        "SECURITY.md",
    }
    for path in sorted(REPO.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(REPO)
        if relative.parts[0] in {".git", ".pytest_cache", "__pycache__"}:
            continue
        if relative.name in allowed or "__pycache__" in relative.parts:
            continue
        if path.suffix not in {".py", ".json", ".toml", ".txt", ".md", ".yaml", ".yml"}:
            continue
        content = path.read_text(encoding="utf-8", errors="ignore").lower()
        for name in legacy:
            assert name not in content, f"{relative} mentions {name}"


def test_no_github_actions_workflows() -> None:
    assert not (REPO / ".github" / "workflows").exists()


def test_entity_ids_in_code_use_housemind_prefix() -> None:
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if ENTITY_ID_PATTERN.match(node.value):
                    raise AssertionError(f"{path} hardcodes entity id {node.value}")
