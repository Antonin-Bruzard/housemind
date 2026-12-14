# Provenance

House Mind is a new repository without fork history (A41, H1). It adapts and merges code from two MIT-licensed projects, and their copyright notices stay in `LICENSE`:

- RoomMind (RM), upstream base **v2.1.0**;
- Energy Priority (EP), upstream base **v1.10.1**.

Additions from the forks (RoomMind fork and Energy Priority fork) are also taken over, as listed below. Each taken-over file is adapted to House Mind conventions and audited against S15 (no household data) before its first commit; tests come with the code (A43).

## Origin by folder

| Part | Origin |
|---|---|
| `custom_components/housemind/modules/rooms/` (MPC, thermal model, schedule, presence, window, compressor group) | RM, base v2.1.0 |
| `custom_components/housemind/modules/rooms/` (wake-up, guest, eco return, room priority, hardening) | RoomMind fork additions |
| `custom_components/housemind/modules/devices/`, budget, battery, off-peak hours, quotas | EP, base v1.10.1 |
| `custom_components/housemind/core/` (room allocation, preemption) | EP fork "rooms" feature, merged into the core |
| `frontend/src/card/` | RM and EP cards |
| `custom_components/housemind/core/contract.py`, `custom_components/housemind/ha/`, panel, Energy tab | New code |

## Lot 0 status

At lot 0, `core/contract.py`, `core/validation.py`, `core/allocator.py`, the HA skeleton, the config flow and tests are **new code**. No source file from either upstream project has been copied yet. Entries above describe where later code will come from.

## Rules

- No automatic upstream tracking, no remote pointing to the forks, and no PR, issue or comment towards the upstream authors (A42).
- Any fix from a source project useful here is reported by hand with a test.
- No household data is ever committed, in code, tests, fixtures, commits or PRs (S15); examples use fictional identifiers only.
