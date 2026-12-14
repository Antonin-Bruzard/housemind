"""Fake consumer module used by contract tests only."""

from __future__ import annotations

from datetime import UTC, datetime

from custom_components.housemind.core.contract import ConsumerModule, Demand, Flexibility, Grant


def make_demand(
    key: str = "device_a",
    module: str = "fake",
    *,
    priority: int = 10,
    power_w: float = 1200.0,
    wants_power: bool = True,
    active: bool = False,
    flexibility: Flexibility = Flexibility.PREEMPTIBLE,
    min_on_s: int = 60,
    min_off_s: int = 30,
    hysteresis_w: float = 50.0,
    declared_at: datetime | None = None,
) -> Demand:
    return Demand(
        key=key,
        module=module,
        priority=priority,
        power_w=power_w,
        wants_power=wants_power,
        active=active,
        flexibility=flexibility,
        min_on_s=min_on_s,
        min_off_s=min_off_s,
        hysteresis_w=hysteresis_w,
        declared_at=declared_at or datetime(2026, 1, 15, 12, 0, tzinfo=UTC),
    )


class FakeModule:
    """Minimal module implementing the consumer protocol."""

    def __init__(
        self,
        module_id: str = "fake",
        demands: list[Demand] | None = None,
        *,
        interval_s: float = 10.0,
        fail_setup: bool = False,
        fail_unload: bool = False,
        fail_declare: bool = False,
        fail_apply: bool = False,
    ) -> None:
        self._module_id = module_id
        self.interval_s = interval_s
        self.demands = demands or []
        self.fail_setup = fail_setup
        self.fail_unload = fail_unload
        self.fail_declare = fail_declare
        self.fail_apply = fail_apply
        self.setup_hosts: list[object] = []
        self.setup_calls = 0
        self.unload_calls = 0
        self.received_grants: list[list[Grant]] = []

    @property
    def module_id(self) -> str:
        return self._module_id

    async def async_setup(self, host: object) -> None:
        self.setup_calls += 1
        if self.fail_setup:
            raise RuntimeError("setup failed")
        self.setup_hosts.append(host)

    async def async_unload(self) -> None:
        self.unload_calls += 1
        if self.fail_unload:
            raise RuntimeError("unload failed")

    def declare(self, now: datetime) -> list[Demand]:
        if self.fail_declare:
            raise RuntimeError("declare failed")
        return self.demands

    def apply(self, grants: list[Grant], now: datetime) -> None:
        if self.fail_apply:
            raise RuntimeError("apply failed")
        self.received_grants.append(list(grants))


assert isinstance(FakeModule(), ConsumerModule)
