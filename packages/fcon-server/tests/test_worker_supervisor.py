"""The worker's supervisor running (engine-workers, design decisions 3 and 6): its row, its heartbeat, its clean stop.

Each test runs the supervisor on a thread of its own, with a heartbeat every 50 ms, and asks it
to stop through the event a stop signal sets.
"""

import logging
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import psycopg
import pytest

from fcon_server.data.partitions import ensure_partition, parse_scheme
from fcon_server.engine.runs import NewRun, add_run, start_run
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.clock import SystemClock
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import ConnectionSource, Store
from fcon_server.users.rights import Caller, Role
from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.hosts import HostedCode
from fcon_server.worker.listing import ListedWorker, list_workers
from fcon_server.worker.supervisor import WorkerSettings, run_worker

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

ORDERS_1 = HostedCode(Hosted("orders", "1.0"), Path("src"), "orders")  # its code never runs: no task is queued
QUICK = WorkerSettings(beat_every_s=0.05)
WITHIN_S = 10


DATASETS = """
import time

import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource


class Slow(MemorySource):
    # A source that takes a while over each block.

    def read(self, ctx, pos, partition=None):
        for block in super().read(ctx, pos, partition):
            time.sleep(0.5)
            yield block


orders = fc.Dataset("orders", source=MemorySource([{"id": 1}, {"id": 2}], key="id"), key="id", change=fc.Full())
orders_flow = fc.Flow("orders-copy", orders, to=[MemoryDestination("orders-copy-destination")])
slow = fc.Dataset("slow", source=Slow([{"id": 1}, {"id": 2}], key="id", block_size=1), key="id", change=fc.Full())
slow_flow = fc.Flow("slow-copy", slow, to=[MemoryDestination("slow-copy-destination")])
class Hung(MemorySource):
    # A source that never gives a block.

    def read(self, ctx, pos, partition=None):
        while True:
            time.sleep(1)
        yield from ()


hung = fc.Dataset("hung", source=Hung([], key="id"), key="id", change=fc.Full())
hung_flow = fc.Flow("hung-copy", hung, to=[MemoryDestination("hung-copy-destination")])
slower = fc.Dataset("slower", source=Slow([{"id": 1}, {"id": 2}], key="id", block_size=1), key="id", change=fc.Full())
slower_flow = fc.Flow("slower-copy", slower, to=[MemoryDestination("slower-copy-destination")])
"""


@dataclass(frozen=True)
class Id:
    id: UUID


@dataclass(frozen=True)
class State:
    state: str


_ENTRY = "SELECT id FROM fcon.catalog_entry WHERE tenant_id = %(tenant_id)s AND name = %(name)s"
_STATE = "SELECT state FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s"


def queue_read(store: Store, tenant: Context, package: str, dataset: str = "orders") -> UUID:
    """A run of the dataset's flow, started, with a read of the whole dataset on version 1.0 queued; the read's id."""
    with store.transaction(tenant) as tx:
        flow = tx.fetch_one(Id, _ENTRY, {"name": f"{package}.{dataset}-copy"})
        dataset_entry = tx.fetch_one(Id, _ENTRY, {"name": f"{package}.{dataset}"})
        assert flow is not None and dataset_entry is not None
        partition = ensure_partition(tx, dataset_entry.id, parse_scheme(""), {})
        run_id = add_run(tx, NewRun(flow_id=flow.id, started_by="backfill"))
        assert run_id is not None
        start_run(tx, run_id)
        task_id = add_task(tx, NewTask("read", flow.id, "1.0", run_id=run_id, partition_id=partition.id))
    assert task_id is not None
    return task_id


def task_state(store: Store, tenant: Context, task_id: UUID) -> str:
    with store.transaction(tenant) as tx:
        found = tx.fetch_one(State, _STATE, {"id": task_id})
    assert found is not None
    return found.state


@dataclass
class Running:
    stop: threading.Event
    thread: threading.Thread

    def stopped(self) -> None:
        self.stop.set()
        self.thread.join(WITHIN_S)


@contextmanager
def worker_running(
    store: Store, tenant: Context, *code: HostedCode, settings: WorkerSettings = QUICK
) -> Generator[None]:
    """A worker hosting `code`, run on a thread of its own while the block runs, then asked to stop."""
    stop = threading.Event()
    thread = threading.Thread(target=run_worker, args=(store, tenant, code, stop, settings))
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(WITHIN_S)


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
    thread = threading.Thread(target=run_worker, args=(store, tenant, (ORDERS_1,), stop, QUICK))
    thread.start()
    worker = Running(stop, thread)
    yield worker
    worker.stopped()


def test_a_running_worker_is_listed_with_what_it_hosts(store: Store, tenant: Context, running: Running):
    assert wait_for(lambda: [each.hosts for each in listed(store, tenant)] == [(ORDERS_1.hosted,)])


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


class Flaky:
    """The session's connections, but the next `failures` attempts to connect fail, as with the database down."""

    def __init__(self, source: ConnectionSource) -> None:
        self.source = source
        self.failures = 0

    @contextmanager
    def connection(self) -> Generator[psycopg.Connection[tuple[object, ...]]]:
        if self.failures:
            self.failures -= 1
            raise psycopg.OperationalError("the database is down")
        with self.source.connection() as connection:
            yield connection


def test_a_heartbeat_that_fails_is_tried_again_at_the_next_beat(
    store: Store, store_source: ConnectionSource, tenant: Context, force_worker: Callable[..., None]
):
    flaky = Flaky(store_source)
    stop = threading.Event()
    worker = threading.Thread(
        target=run_worker,
        args=(Store(flaky, SystemClock(), new_id), tenant, (ORDERS_1,), stop, QUICK),
    )
    worker.start()
    try:
        assert wait_for(lambda: len(listed(store, tenant)) == 1)
        flaky.failures = 1
        assert wait_for(lambda: flaky.failures == 0)
        [listed_worker] = listed(store, tenant)
        force_worker(tenant, listed_worker.id, last_heard_at=datetime.now(UTC) - timedelta(minutes=1))

        assert wait_for(lambda: not listed(store, tenant)[0].is_gone)
    finally:
        stop.set()
        worker.join(WITHIN_S)


def test_a_worker_runs_a_read_of_a_version_it_hosts_to_its_end(
    store: Store, tenant: Context, record_package: Callable[[str], HostedCode]
):
    code = record_package(DATASETS)
    read = queue_read(store, tenant, code.hosted.package)

    with worker_running(store, tenant, code):
        assert wait_for(lambda: task_state(store, tenant, read) == "done")


def test_a_worker_running_its_tasks_at_once_claims_no_more(
    store: Store, tenant: Context, record_package: Callable[[str], HostedCode]
):
    code = record_package(DATASETS)
    reads = [queue_read(store, tenant, code.hosted.package, dataset) for dataset in ("slow", "slower")]

    def states() -> list[str]:
        return sorted(task_state(store, tenant, each) for each in reads)

    with worker_running(store, tenant, code, settings=replace(QUICK, tasks_at_once=1)):
        assert wait_for(lambda: states() == ["claimed", "queued"])
        time.sleep(0.5)  # the first read is still at its blocks, a second apart
        assert states() == ["claimed", "queued"]
        assert wait_for(lambda: states() == ["done", "done"])


def test_a_claim_that_fails_is_tried_again(
    store_source: ConnectionSource, tenant: Context, caplog: pytest.LogCaptureFixture
):
    flaky = Flaky(store_source)
    caplog.set_level(logging.WARNING, logger="fcon.worker")

    with worker_running(Store(flaky, SystemClock(), new_id), tenant, ORDERS_1):
        flaky.failures = 3  # the heartbeat, every 50 ms, may take some of them
        assert wait_for(lambda: "a claim failed, tried again" in caplog.text)
        assert wait_for(lambda: flaky.failures == 0)  # the database is back before the worker stops


def test_a_task_whose_claim_is_lost_mid_read_is_given_up_without_a_write(
    store: Store,
    tenant: Context,
    record_package: Callable[[str], HostedCode],
    force_task: Callable[..., None],
    caplog: pytest.LogCaptureFixture,
):
    code = record_package(DATASETS)
    read = queue_read(store, tenant, code.hosted.package, "slow")
    caplog.set_level(logging.WARNING, logger="fcon.worker")

    with worker_running(store, tenant, code):
        assert wait_for(lambda: task_state(store, tenant, read) == "claimed")
        force_task(tenant, read, claim_token=new_id())  # another worker claimed it since
        assert wait_for(lambda: any(f"task={read}" in line and "given up" in line for line in caplog.messages))

    assert task_state(store, tenant, read) == "claimed"


PID_DATASETS = """
import os
from pathlib import Path

import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource


class Noting(MemorySource):
    # A source that notes the id of the process reading it.

    def read(self, ctx, pos, partition=None):
        with Path(%(pids)r).open("a", encoding="utf-8") as pids:
            pids.write(str(os.getpid()) + " ")
        yield from super().read(ctx, pos, partition)


orders = fc.Dataset("orders", source=Noting([{"id": 1}], key="id"), key="id", change=fc.Full())
orders_flow = fc.Flow("orders-copy", orders, to=[MemoryDestination("orders-copy-destination")])
returns = fc.Dataset("returns", source=Noting([{"id": 1}], key="id"), key="id", change=fc.Full())
returns_flow = fc.Flow("returns-copy", returns, to=[MemoryDestination("returns-copy-destination")])
"""


def test_the_next_task_of_a_version_takes_its_warm_host(
    store: Store, tenant: Context, record_package: Callable[[str], HostedCode], tmp_path: Path
):
    pids = tmp_path / "pids.txt"
    code = record_package(PID_DATASETS % {"pids": str(pids)})
    first = queue_read(store, tenant, code.hosted.package, "orders")

    with worker_running(store, tenant, code, settings=replace(QUICK, tasks_at_once=1)):
        assert wait_for(lambda: task_state(store, tenant, first) == "done")
        second = queue_read(store, tenant, code.hosted.package, "returns")
        assert wait_for(lambda: task_state(store, tenant, second) == "done")

    first_pid, second_pid = pids.read_text(encoding="utf-8").split()
    assert second_pid == first_pid


def test_a_read_past_its_time_limit_is_stopped_to_be_tried_again(
    store: Store, tenant: Context, record_package: Callable[[str], HostedCode]
):
    code = record_package(DATASETS)
    read = queue_read(store, tenant, code.hosted.package, "hung")

    with worker_running(store, tenant, code, settings=replace(QUICK, read_time_limit_s=1.0)):
        assert wait_for(lambda: task_state(store, tenant, read) == "queued" and bool(attempts_of(store, tenant, read)))

    assert attempts_of(store, tenant, read) == ["retried: over its time limit"]


@dataclass(frozen=True)
class Attempt:
    outcome: str
    error_message: str | None


def attempts_of(store: Store, tenant: Context, task_id: UUID) -> list[str]:
    with store.transaction(tenant) as tx:
        attempts = tx.fetch_all(
            Attempt,
            "SELECT outcome, error_message FROM fcon.task_attempt WHERE tenant_id = %(tenant_id)s"
            " AND task_id = %(id)s ORDER BY attempt",
            {"id": task_id},
        )
    return [f"{each.outcome}: {each.error_message}" for each in attempts]


def test_a_worker_asked_to_stop_mid_read_lets_the_read_end_and_claims_no_more(
    store: Store, tenant: Context, record_package: Callable[[str], HostedCode]
):
    code = record_package(DATASETS)
    first = queue_read(store, tenant, code.hosted.package, "slow")
    stop = threading.Event()
    worker = threading.Thread(target=run_worker, args=(store, tenant, (code,), stop, replace(QUICK, tasks_at_once=1)))
    worker.start()
    assert wait_for(lambda: task_state(store, tenant, first) == "claimed")
    second = queue_read(store, tenant, code.hosted.package, "slower")

    stop.set()
    worker.join(WITHIN_S)

    assert not worker.is_alive()
    assert (task_state(store, tenant, first), task_state(store, tenant, second)) == ("done", "queued")
    assert listed(store, tenant) == ()


def test_a_version_whose_host_fails_to_start_is_shown_failing_its_read_tried_again(
    store: Store, tenant: Context, record_package: Callable[[str], HostedCode], force_task: Callable[..., None]
):
    code = record_package(DATASETS)
    not_loading = replace(code, module=f"{code.module}_missing")
    read = queue_read(store, tenant, code.hosted.package)

    with worker_running(store, tenant, not_loading):
        assert wait_for(lambda: [each.states for each in listed(store, tenant)] == [{code.hosted: "failing"}])
        force_task(tenant, read, not_before=datetime.now(UTC) - timedelta(minutes=1))  # its wait skipped
        time.sleep(1)  # within the version's first pause: the worker leaves its work alone

    assert attempts_of(store, tenant, read) == ["retried: its package failed to start"]
    assert task_state(store, tenant, read) == "queued"


@dataclass(frozen=True)
class Ran:
    worker_id: UUID
    run_id: UUID
    claim_token: UUID


_RAN = """
    SELECT worker.id AS worker_id, task.run_id, attempt.claim_token
    FROM fcon.task AS task
    JOIN fcon.task_attempt AS attempt ON attempt.tenant_id = task.tenant_id AND attempt.task_id = task.id
    CROSS JOIN fcon.worker AS worker
    WHERE task.tenant_id = %(tenant_id)s AND attempt.tenant_id = %(tenant_id)s AND worker.tenant_id = %(tenant_id)s
        AND task.id = %(id)s
"""


def test_the_workers_log_names_tenant_worker_task_run_and_version_never_the_claim_token(
    store: Store, tenant: Context, record_package: Callable[[str], HostedCode], caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="fcon.worker")
    code = record_package(DATASETS)
    read = queue_read(store, tenant, code.hosted.package)

    with worker_running(store, tenant, code):
        assert wait_for(lambda: task_state(store, tenant, read) == "done")

    with store.transaction(tenant) as tx:
        ran = tx.fetch_one(Ran, _RAN, {"id": read})
    assert ran is not None
    lines = [each.getMessage() for each in caplog.records if each.name == "fcon.worker"]
    worker_names = f"tenant={tenant.tenant_id} worker={ran.worker_id}"
    task_names = f"{worker_names} task={read} run={ran.run_id} package={code.hosted.package} version=1.0"
    for event, names in [
        ("worker started", worker_names),
        ("task claimed", task_names),
        ("host started", task_names),
        ("task ended done", task_names),
        ("worker stopped", worker_names),
    ]:
        assert any(line.startswith(event) and names in line for line in lines), (event, lines)
    assert str(ran.claim_token) not in caplog.text


def test_a_task_whose_host_cannot_be_started_is_tried_again_and_the_worker_goes_on(
    store: Store,
    tenant: Context,
    record_package: Callable[[str], HostedCode],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.WARNING, logger="fcon.worker")
    code = record_package(DATASETS)
    nowhere = replace(code, source=tmp_path / "no-such-folder")  # the host's working folder is missing
    read = queue_read(store, tenant, code.hosted.package)

    with worker_running(store, tenant, nowhere):
        assert wait_for(lambda: bool(attempts_of(store, tenant, read)))
        alive = [each.is_gone for each in listed(store, tenant)]

    [attempt] = attempts_of(store, tenant, read)
    assert attempt.startswith("retried: the worker could not run it: ")
    assert alive == [False]
    assert any(f"task={read}" in line and "could not run it" in line for line in caplog.messages)


@dataclass(frozen=True)
class Blocks:
    count: int


_BLOCKS = "SELECT count(*) AS count FROM fcon.record_block WHERE tenant_id = %(tenant_id)s AND kind = 'records'"


def test_a_task_whose_attempt_cannot_be_ended_is_logged_and_the_worker_goes_on(
    store: Store,
    store_source: ConnectionSource,
    tenant: Context,
    record_package: Callable[[str], HostedCode],
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.WARNING, logger="fcon.worker")
    code = record_package(DATASETS)
    read = queue_read(store, tenant, code.hosted.package, "slow")
    flaky = Flaky(store_source)

    def blocks() -> int:
        with store.transaction(tenant) as tx:
            found = tx.fetch_one(Blocks, _BLOCKS)
        return 0 if found is None else found.count

    with worker_running(
        Store(flaky, SystemClock(), new_id), tenant, code, settings=replace(QUICK, beat_every_s=60, tasks_at_once=1)
    ):
        assert wait_for(lambda: blocks() == 1)
        # Running its one task, the worker claims no other: the second block, the read's clean-up and
        # the attempt's end are the next three connections, and all meet the database down.
        flaky.failures = 3
        assert wait_for(lambda: any(f"task={read}" in line and "not ended" in line for line in caplog.messages))
        heard = len(listed(store, tenant))

    assert heard == 1
    assert task_state(store, tenant, read) == "claimed"  # the sweeper returns it
