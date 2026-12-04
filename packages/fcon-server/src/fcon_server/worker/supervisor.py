"""The worker's supervisor (engine-workers, design decision 3; ADR 0031): `fcon worker` runs it until told to stop.

It adds the worker's row, starts the heartbeat on a thread of its own, then waits for the stop
event a stop signal sets, and marks the row stopped. Claiming tasks and starting package hosts come with the read effect
(tasks 3.3 to 3.5).
"""

import logging
import threading
from dataclasses import dataclass
from importlib.metadata import version
from uuid import UUID

from fcon_server.store.context import Context
from fcon_server.store.errors import StoreError
from fcon_server.store.transaction import Store
from fcon_server.worker.heartbeats import beat, start_worker, stop_worker
from fcon_server.worker.hosts import HostedCode

log = logging.getLogger("fcon.worker")

CODE_VERSION = version("fcon-server")  # the product's code a worker runs, shown in the list of workers
BEAT_EVERY_S = 10.0  # a heartbeat's period (#42 round 3): three missed, and the worker is shown as gone
# On Windows a wait with no timeout keeps the main thread from running a signal handler, so the
# stop signal's handler, which sets `stop`, would never run: the main thread waits in slices.
STOP_CHECK_S = 0.5


@dataclass(frozen=True)
class WorkerSettings:
    """How a worker runs: its heartbeat's period."""

    beat_every_s: float = BEAT_EVERY_S


def _beat_until(store: Store, context: Context, worker_id: UUID, stop: threading.Event, beat_every_s: float) -> None:
    """Marks the worker as heard from every `beat_every_s` until `stop` is set: the heartbeat thread's work.

    A beat that fails (the database out of reach) is logged and tried again at the next one, so a
    worker that is running is not shown as gone once the database is back.
    """
    while not stop.wait(beat_every_s):
        try:
            beat(store, context, worker_id)
        except StoreError as err:
            log.warning("worker %s: a heartbeat failed, tried again in %.0f s: %s", worker_id, beat_every_s, err)


def run_worker(
    store: Store,
    context: Context,
    code: tuple[HostedCode, ...],
    stop: threading.Event,
    settings: WorkerSettings = WorkerSettings(),  # frozen, so one shared default is safe
) -> None:
    """Runs a worker hosting the package versions whose `code` it is given until `stop` is set.

    Once stopped, its row says so, and the list of workers leaves it out.
    """
    worker_id = start_worker(store, context, CODE_VERSION, tuple(each.hosted for each in code))
    heartbeat = threading.Thread(
        target=_beat_until,
        args=(store, context, worker_id, stop, settings.beat_every_s),
        name="fcon-heartbeat",
        daemon=True,
    )
    heartbeat.start()
    while not stop.wait(STOP_CHECK_S):
        pass  # the claim loop comes here with the read effect (task 3.3)
    heartbeat.join()
    stop_worker(store, context, worker_id)
