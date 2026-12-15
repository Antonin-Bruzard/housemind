# Changelog

All notable changes to House Mind are documented in this file. The project follows semantic versioning from `0.1.0`.

## Unreleased

### Added

- Integration skeleton for the `housemind` domain: `manifest.json`, `hacs.json`, setup/unload and a single-instance config flow without parameters.
- Frozen module/arbiter contract in `core/contract.py`: `Demand`, `Grant`, three flexibility levels, stable reason codes and the `ConsumerModule` protocol.
- Input and value validation in `core/validation.py`: finite numbers, bounds, timestamps and freshness.
- Minimal arbiter cycle in `core/allocator.py`: collects demands, refuses by default, reports stale demands and isolates module errors.
- Energy budget in `core/budget.py`: estimated and measured-grid modes, base load excluding active managed consumers, battery discharge floor/cap/charge deadband, per-reading freshness validation and invalid-budget reporting (A14, A19, S3, S20).
- `battery_use_cap` option on `EnergyConfig` (default `False`, as in EP): measured-grid mode only adds the remaining discharge-cap headroom as battery contribution when enabled.
- Complete core arbiter in `core/allocator.py`: the six A15 invariants, priority ordering and tie-breaking (A16), hysteresis and minimum on/off durations (A17), preemption with least-priority cuts and superfluous-cut removal (A18), `grid_max`, fail-safe stop and invalid demands (A19), and cautious restart handling (A20).
- Module registry in `ha/modules.py` (empty in production for lot 0).
- Pure device logic in `modules/devices/logic/`: validated `DeviceConfig` and `DeviceState`, `Action`, and `build_demand`, `decide_action`, `deficit_s`, `detect_manual_action`, `update_runtime` with 24-hour sliding runtime, minimum 24-hour quota, off-peak fallback (`hc_fallback`), manual forcing, manual grace and manual action detection (Energy Priority 1.10.1 semantics).
- English and French translations, including every reason code.
- Frontend tooling under `frontend/` (TypeScript strict, Lit, Vite, ESLint, Prettier, Vitest + happy-dom) and the `custom:housemind-energy-card` Lovelace card with English/French locales, narrow layout, preemption banner, sensors-unavailable state and a minimal panel entry placeholder for lot 4 (A35, A37, A38, A40, S8).
- Tests for the contract, validation, the arbiter cycle, a fake module, architecture rules and the Home Assistant config flow.
- Development tooling configuration (`pyproject.toml`, pinned `requirements-dev.txt`).
- Repository documentation: `README.md`, `README.fr.md`, `PROVENANCE.md` and this changelog.
- The minimal arbiter cycle is not scheduled periodically yet; periodic scheduling arrives in lot 1.
- Known: module setup failure → no retry (`ConfigEntryNotReady` planned for lot 1).

### Decided deviations from Energy Priority 1.10.1 (A46)

- Preemption follows A18: least-priority eligible consumers are cut first, superfluous cuts are removed by trying the most-priority ones first, nothing is cut when the released power is insufficient, and preempted grants carry `preempted_by = "<module>:<key>"`.
- Battery invalid, stale or missing readings contribute zero discharge in measured-grid mode (safe fallback rather than assuming full cap headroom).
- Battery sign convention is fixed: positive means charging, negative means discharging; the Home Assistant layer will invert the sensor value if needed.
- A stale or invalid `active` demand is no longer counted as a managed consumer: its power is left inside the measured base load.
- A `protected` consumer is served without a `grid_max` check; only `forced` grants are checked against `grid_max` (A19).
