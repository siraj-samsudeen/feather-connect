"""The worker's supervisor (engine-workers, design decision 3; ADR 0031): `fcon worker` runs it until told to stop.

It adds the worker's row, then waits for the stop event a stop signal sets. Claiming tasks and
starting package hosts come with the read effect (tasks 3.3 to 3.5).
"""

import threading
from importlib.metadata import version

from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.worker.heartbeats import Hosted, start_worker

CODE_VERSION = version("fcon-server")  # the product's code a worker runs, shown in the list of workers
BEAT_EVERY_S = 10.0  # a heartbeat's period (#42 round 3): three missed, and the worker is shown as gone


def run_worker(
    store: Store, context: Context, hosted: tuple[Hosted, ...], stop: threading.Event, beat_every_s: float = BEAT_EVERY_S
) -> None:
    """Runs a worker hosting the `hosted` package versions until `stop` is set, heard from every `beat_every_s`."""
    start_worker(store, context, CODE_VERSION, hosted)
    stop.wait()
