"""Registry of consumer modules."""

from __future__ import annotations

from ..core.contract import ConsumerModule

MODULES: list[type[ConsumerModule]] = []
