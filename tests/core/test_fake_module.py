"""Contract test for a fake module registered outside modules/ (A12)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.housemind.core.allocator import Arbiter
from custom_components.housemind.core.contract import ConsumerModule, Reason
from tests.fake_module import FakeModule, make_demand

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


async def test_fake_module_lifecycle_and_grants_without_core_changes() -> None:
    module = FakeModule("fake")
    assert isinstance(module, ConsumerModule)
    assert module.interval_s == 10.0

    host = object()
    await module.async_setup(host)
    assert module.setup_calls == 1
    assert module.setup_hosts == [host]

    module.demands = [
        make_demand("device_a", declared_at=NOW),
        make_demand("device_b", declared_at=NOW, wants_power=False),
    ]
    arbiter = Arbiter()
    results = arbiter.run_cycle([module], NOW)
    assert {grant.key for grant in results["fake"]} == {"device_a", "device_b"}
    assert len(module.received_grants) == 1

    module.demands = [
        make_demand("device_a", declared_at=NOW - timedelta(seconds=31), wants_power=True)
    ]
    results = arbiter.run_cycle([module], NOW)
    assert results["fake"][0].reason is Reason.STALE_DEMAND
    assert len(module.received_grants) == 2

    await module.async_unload()
    assert module.unload_calls == 1
