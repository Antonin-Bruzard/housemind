# House Mind

Home Assistant integration that manages household energy (solar budget, grid, battery) and room heating or cooling, with a shared arbiter that allocates available power by priority.

**Status: 0.1.0.** Lot 1 delivers the complete energy arbiter, the devices module with Energy Priority 1.10.1 parity (see [ADR-040](docs/adr/ADR-040-devices-parity.md) for the decided deviations), the Home Assistant layer (scheduled coordinator, versioned storage, entities, admin WebSocket commands, manual force bounded to 24 hours) and the energy card built at release. The rooms module (lot 2), coupling (lot 3) and the configuration panel (lot 4) are not included yet; there is no configuration screen, settings are managed through admin WebSocket commands until the panel arrives. See [`CHANGELOG.md`](CHANGELOG.md) and [`ARCHITECTURE.md`](ARCHITECTURE.md) / [`SECURITY.md`](SECURITY.md) (in French) for the design and security rules.

## Installation

House Mind requires Home Assistant 2026.5.0 or later. It is distributed as a HACS custom repository:

1. In HACS, add `https://github.com/Antonin-Bruzard/housemind` as a custom repository of type Integration.
2. Install **House Mind** and restart Home Assistant.
3. Add the integration from Devices & services. It creates a single config entry without parameters and, with no settings configured, grants nothing.

The frontend bundles (`housemind-card.js`, `housemind-panel.js`) are built at release time and shipped in the release archive; they are never committed to the repository.

## Overview

House Mind is built around a single arbiter and consumer modules:

- modules declare a `Demand` per consumer every cycle;
- the arbiter returns a `Grant` per consumer;
- the module/arbiter contract in `custom_components/housemind/core/contract.py` is frozen from lot 0.

Energy sources (solar, load, grid, battery, SoC, off-peak entity) and devices (name, controlled entity, rated power, priority, minimum on/off durations, hysteresis, flexibility, off-peak fallback, 24-hour quota, manual grace) are configured with the admin WebSocket commands under `housemind/`: `config/get`, `energy/set`, `devices/list`, `devices/add`, `devices/update`, `devices/remove` and `plan/get`. All commands require an administrator account (S9). The `housemind_energy_plan` entity and the `custom:housemind-energy-card` card display the current allocation.

## Development

Requires Python 3.14; tests run against Home Assistant 2026.5.0 (the declared minimum).

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest --cov=custom_components/housemind --cov-fail-under=95
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy
```

The frontend is checked and tested separately under `frontend/` with `npm ci --ignore-scripts`, `npx tsc --noEmit`, `npx eslint src/`, `npx prettier --check src/` and `npm test`.

## Provenance

House Mind merges code from two MIT-licensed projects, without fork history:

- [RoomMind](https://github.com/snazzybean/roommind) (SnazzyBean) for per-room heating and cooling;
- [Energy Priority](https://github.com/guillian77/ha-energy-priority) (guillian77) for solar surplus allocation between devices.

Copyright notices of both authors are kept in [`LICENSE`](LICENSE). Details per folder are in [`PROVENANCE.md`](PROVENANCE.md).

## Français

Voir [`README.fr.md`](README.fr.md).
