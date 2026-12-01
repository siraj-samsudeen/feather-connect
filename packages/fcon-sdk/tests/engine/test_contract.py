"""The shared contract scenarios (`fcon_sdk.testing.contract`), run against the in-memory engine; issue 54 runs them against Postgres."""

from collections.abc import Callable

import pytest

from fcon_sdk.engine import ControlledClock, MemoryEngine
from fcon_sdk.testing.contract import CONTRACT_SCENARIOS, EngineFactory


@pytest.mark.parametrize("scenario", CONTRACT_SCENARIOS, ids=lambda each: each.__name__)
def test_the_memory_engine_keeps_the_contract(scenario: Callable[[EngineFactory], None]) -> None:
    def make(clock: ControlledClock) -> MemoryEngine:
        return MemoryEngine(clock)

    scenario(make)
