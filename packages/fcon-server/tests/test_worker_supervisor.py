"""The worker's supervisor running (engine-workers, design decisions 3 and 6): its row, its heartbeat, its clean stop.

Each test runs the supervisor on a thread of its own, with a heartbeat every 50 ms, and asks it
to stop through the event a stop signal sets.
"""

import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Caller, Role
from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.listing import ListedWorker, list_workers
from fcon_server.worker.supervisor import run_worker

pytestmark = pytest.mark.database

ORDERS_1 = Hosted("orders", "1.0")
WITHIN_S = 10


@dataclass
class Running:
    stop: threading.Event
    thread: threading.Thread

    def stopped(self) -> None:
        self.stop.set()
        self.thread.join(WITHIN_S)


def listed(store: Store, tenant: Context) -> tuple[ListedWorker, ...]:
    return list_workers(store, Caller(tenant, Role.VIEWER)).workers


def wait_for(found: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WITHIN_S
    while not found() and time.monotonic() < deadline:
        time.sleep(0.02)
    return found()


@pytest.fixture
def running(store: Store, tenant: Context) -> Iterator[Running]:
    stop = threading.Event()
    thread = threading.Thread(target=run_worker, args=(store, tenant, (ORDERS_1,), stop), kwargs={"beat_every_s": 0.05})
    thread.start()
    worker = Running(stop, thread)
    yield worker
    worker.stopped()


def test_a_running_worker_is_listed_with_what_it_hosts(store: Store, tenant: Context, running: Running):
    assert wait_for(lambda: [each.hosts for each in listed(store, tenant)] == [(ORDERS_1,)])


def test_a_running_worker_beats_while_it_runs(
    store: Store, tenant: Context, running: Running, force_worker: Callable[..., None]
):
    assert wait_for(lambda: len(listed(store, tenant)) == 1)
    [worker] = listed(store, tenant)
    force_worker(tenant, worker.id, last_heard_at=datetime.now(UTC) - timedelta(minutes=1))

    assert wait_for(lambda: not listed(store, tenant)[0].is_gone)


def test_a_worker_asked_to_stop_is_no_longer_listed(store: Store, tenant: Context, running: Running):
    assert wait_for(lambda: len(listed(store, tenant)) == 1)

    running.stopped()

    assert listed(store, tenant) == ()
