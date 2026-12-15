"""Registry of consumer modules (A12)."""

from __future__ import annotations

from ..core.contract import ConsumerModule
from ..modules.devices.adapters.module import DevicesModule

MODULES: list[type[ConsumerModule]] = [DevicesModule]
