"""What the in-memory engine hands a connector's call (`ctx`), and `Killed`, the crash a test injects.

`RunContext` is the engine's `fcon_sdk.Context`: the connector's settings in force, a logger named
for the dataset or route, the run's clock, and `cancelled` (always false: the engine has no cancel
flag, #49 round 3). `Killed` stands for a host crash inside one process (design decision 5): a
`BaseException`, so a connector's own `except Exception` cannot swallow it.
"""

import logging
from collections.abc import Mapping
from datetime import datetime

from fcon_sdk.connectors import Destination, Source
from fcon_sdk.engine.clock import ControlledClock
from fcon_sdk.settings import Settings


class Killed(BaseException):
    """A crash of the process running a connector: the attempt has no outcome and spends no try."""


class RunContext:
    """The `ctx` of one connector in one run: its settings, its logger, the clock, and never cancelled."""

    def __init__(self, settings: Settings | None, log: logging.Logger, clock: ControlledClock) -> None:
        self.settings = settings
        self.log = log
        self.cancelled = False
        self._clock = clock

    def clock(self) -> datetime:
        """The run's time now, in UTC."""
        return self._clock.now()


def context_for(
    connector: Source | Destination,
    name: str,
    clock: ControlledClock,
    values: Mapping[str, Mapping[str, object]],
    secrets: Mapping[str, str],
) -> RunContext:
    """The context of a dataset's source or a route's destination, by its name.

    Its settings are the connector's settings class resolved with `values[name]` as the project's
    layer and `secrets`; None when the connector declares no settings. Raises `FlowCodeError` from
    the resolving.
    """
    settings = None
    if connector.settings is not None:
        settings = connector.settings.resolve(project=values.get(name, {}), secrets=secrets).values
    return RunContext(settings, logging.getLogger(f"fcon.flow.{name}"), clock)
