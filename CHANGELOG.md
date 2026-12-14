# Changelog

All notable changes to House Mind are documented in this file. The project follows semantic versioning from `0.1.0`.

## Unreleased

### Added

- Integration skeleton for the `housemind` domain: `manifest.json`, `hacs.json`, setup/unload and a single-instance config flow without parameters.
- Frozen module/arbiter contract in `core/contract.py`: `Demand`, `Grant`, three flexibility levels, stable reason codes and the `ConsumerModule` protocol.
- Input and value validation in `core/validation.py`: finite numbers, bounds, timestamps and freshness.
- Minimal arbiter cycle in `core/allocator.py`: collects demands, refuses by default, reports stale demands and isolates module errors.
- Module registry in `ha/modules.py` (empty in production for lot 0).
- Pure device logic in `modules/devices/logic/`: validated `DeviceConfig` and `DeviceState`, `Action`, and `build_demand`, `decide_action`, `deficit_s`, `detect_manual_action`, `update_runtime` with 24-hour sliding runtime, minimum 24-hour quota, off-peak fallback (`hc_fallback`), manual forcing, manual grace and manual action detection (Energy Priority 1.10.1 semantics).
- English and French translations, including every reason code.
- Tests for the contract, validation, the arbiter cycle, a fake module, architecture rules and the Home Assistant config flow.
- Development tooling configuration (`pyproject.toml`, pinned `requirements-dev.txt`).
- Repository documentation: `README.md`, `README.fr.md`, `PROVENANCE.md` and this changelog.
- The minimal arbiter cycle is not scheduled periodically yet; periodic scheduling arrives in lot 1.
- Known: module setup failure → no retry (`ConfigEntryNotReady` planned for lot 1).
