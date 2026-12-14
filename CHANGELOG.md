# Changelog

All notable changes to House Mind are documented in this file. The project follows semantic versioning from `0.1.0`.

## Unreleased

### Added

- Integration skeleton for the `housemind` domain: `manifest.json`, `hacs.json`, setup/unload and a single-instance config flow without parameters.
- Frozen module/arbiter contract in `core/contract.py`: `Demand`, `Grant`, three flexibility levels, stable reason codes and the `ConsumerModule` protocol.
- Input and value validation in `core/validation.py`: finite numbers, bounds, timestamps and freshness.
- Minimal arbiter cycle in `core/allocator.py`: collects demands, refuses by default, reports stale demands and isolates module errors.
- Energy budget in `core/budget.py`: estimated and measured-grid modes, base load excluding active managed consumers, battery discharge floor/cap/charge deadband, per-reading freshness validation and invalid-budget reporting (A14, A19, S3, S20).
- Complete core arbiter in `core/allocator.py`: the six A15 invariants, priority ordering and tie-breaking (A16), hysteresis and minimum on/off durations (A17), preemption with least-priority cuts and superfluous-cut removal (A18), `grid_max`, fail-safe stop and invalid demands (A19), and cautious restart handling (A20).
- Module registry in `ha/modules.py` (empty in production for lot 0).
- English and French translations, including every reason code.
- Tests for the contract, validation, the arbiter cycle, a fake module, architecture rules and the Home Assistant config flow.
- Development tooling configuration (`pyproject.toml`, pinned `requirements-dev.txt`).
- Repository documentation: `README.md`, `README.fr.md`, `PROVENANCE.md` and this changelog.
- The minimal arbiter cycle is not scheduled periodically yet; periodic scheduling arrives in lot 1.
- Known: module setup failure → no retry (`ConfigEntryNotReady` planned for lot 1).
