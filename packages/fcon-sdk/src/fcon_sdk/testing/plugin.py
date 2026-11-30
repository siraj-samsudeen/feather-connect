"""The test kit's pytest fixtures, turned on by a project's `conftest.py`: `pytest_plugins = ["fcon_sdk.testing.plugin"]` (ADR 0026).

- `fcon_clock`: a controlled clock, so a test sets the time and retries take no real time.
- `fcon_engine`: a new in-memory engine on that clock, empty for each test.

The memory connectors, faults and the connector kit are imported from `fcon_sdk.testing`. The
only module of the flow library that imports pytest, which comes with `fcon-sdk[testing]`.
"""

import pytest

from fcon_sdk.engine import ControlledClock, MemoryEngine


@pytest.fixture
def fcon_clock() -> ControlledClock:
    """A controlled clock for the test, at the real time when the test starts."""
    return ControlledClock()


@pytest.fixture
def fcon_engine(fcon_clock: ControlledClock) -> MemoryEngine:
    """An empty in-memory engine running on the test's clock."""
    return MemoryEngine(fcon_clock)
