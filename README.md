# House Mind

Home Assistant integration that manages household energy (solar budget, grid, battery) and room heating or cooling, with a shared arbiter that allocates available power by priority.

**Status: under development.** The integration is a skeleton; no release has been published yet. See [`CHANGELOG.md`](CHANGELOG.md) for what is in progress and [`ARCHITECTURE.md`](ARCHITECTURE.md) / [`SECURITY.md`](SECURITY.md) (in French) for the design and security rules.

## Overview

House Mind is built around a single arbiter and consumer modules:

- modules declare a `Demand` per consumer every cycle;
- the arbiter returns a `Grant` per consumer;
- the module/arbiter contract in `custom_components/housemind/core/contract.py` is frozen from lot 0.

The integration has a single config entry without parameters. Settings will live in the House Mind panel in a later lot.

## Development

Requires Python 3.14; tests run against Home Assistant 2026.5.0 (the declared minimum).

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest --cov=custom_components/housemind --cov-fail-under=95
.venv/bin/ruff check .
.venv/bin/mypy
```

## Provenance

House Mind merges code from two MIT-licensed projects, without fork history:

- [RoomMind](https://github.com/snazzybean/roommind) (SnazzyBean) for per-room heating and cooling;
- [Energy Priority](https://github.com/guillian77/ha-energy-priority) (guillian77) for solar surplus allocation between devices.

Copyright notices of both authors are kept in [`LICENSE`](LICENSE). Details per folder are in [`PROVENANCE.md`](PROVENANCE.md).

## Français

Voir [`README.fr.md`](README.fr.md).
