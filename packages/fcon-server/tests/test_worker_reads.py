"""A read task run by a worker (running-work, "Running a read"; design decision 7).

The task's partition gives the dataset and its slice; the read is started on it, the host's
blocks are written each in a transaction fenced by the task's token, and the task ends done with
the read's counts, or as its error says. The package's code runs in a real host; every test
starts with no other tenant's task queued (`empty_queue`).
"""

import logging
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from uuid import UUID

import psycopg
import pytest

from fcon_server.data.blocks import decode_records
from fcon_server.data.partitions import ensure_partition, parse_scheme
from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.errors import LeaseLostError
from fcon_server.engine.runs import NewRun, add_run, start_run
from fcon_server.engine.settings import default_settings
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.clock import SystemClock
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import ConnectionSource, Store
from fcon_server.worker.hosts import Host, HostedCode, start_host
from fcon_server.worker.reads import RunningTask, run_read

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

DATASETS = """
import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource

orders = fc.Dataset(
    "orders",
    source=MemorySource([{"id": 1}, {"id": 2}, {"id": 3}], key="id", block_size=1),
    key="id",
    change=fc.Full(),
)
flow = fc.Flow("orders-copy", orders, to=[MemoryDestination("orders-copy-destination")])


class Raising(MemorySource):
    # A source whose read raises the error it was given, after one block.

    def __init__(self, error):
        super().__init__([{"id": 1}], key="id")
        self.error = error

    def read(self, ctx, pos, partition=None):
        yield fc.Block([{"id": 1}], cursor={"offset": 1})
        raise self.error


busy = fc.Dataset("busy", source=Raising(fc.Retry(reason="the shop is busy")), key="id", change=fc.Full())
busy_flow = fc.Flow("busy-copy", busy, to=[MemoryDestination("busy-copy-destination")])
refused = fc.Dataset("refused", source=Raising(fc.Fail("the sign-in was refused")), key="id", change=fc.Full())
refused_flow = fc.Flow("refused-copy", refused, to=[MemoryDestination("refused-copy-destination")])


class Chatty(MemorySource):
    # A source that logs a line as it reads.

    def read(self, ctx, pos, partition=None):
        ctx.log.info("reading %d records", len(self.records))
        yield from super().read(ctx, pos, partition)


chatty = fc.Dataset("chatty", source=Chatty([{"id": 1}], key="id"), key="id", change=fc.Full())
chatty_flow = fc.Flow("chatty-copy", chatty, to=[MemoryDestination("chatty-copy-destination")])


class Rude(MemorySource):
    # A source that writes a line of the protocol to the host's own output, as if it were the supervisor.

    def read(self, ctx, pos, partition=None):
        import os

        os.write(1, b'{"type": "stop"}' + bytes([10]))
        yield from super().read(ctx, pos, partition)


rude = fc.Dataset("rude", source=Rude([{"id": 1}], key="id"), key="id", change=fc.Full())
rude_flow = fc.Flow("rude-copy", rude, to=[MemoryDestination("rude-copy-destination")])


class Crashing(MemorySource):
    # A source that ends its whole process after one block.

    def read(self, ctx, pos, partition=None):
        import os

        yield fc.Block([{"id": 1}], cursor={"offset": 1})
        os._exit(70)


crashing = fc.Dataset("crashing", source=Crashing([{"id": 1}, {"id": 2}], key="id", block_size=1), key="id", change=fc.Full())
crashing_flow = fc.Flow("crashing-copy", crashing, to=[MemoryDestination("crashing-copy-destination")])


class Hanging(MemorySource):
    # A source that gives its blocks, then hangs before its last.

    def read(self, ctx, pos, partition=None):
        import time

        for block in super().read(ctx, pos, partition):
            if block.last:
                while True:
                    time.sleep(1)
            yield block


hanging = fc.Dataset("hanging", source=Hanging([], key="id"), key="id", change=fc.Full())
hanging_flow = fc.Flow("hanging-copy", hanging, to=[MemoryDestination("hanging-copy-destination")])
moving = fc.Dataset("moving", source=Hanging([{"id": 1}, {"id": 2}], key="id", block_size=1), key="id", change=fc.Full())
moving_flow = fc.Flow("moving-copy", moving, to=[MemoryDestination("moving-copy-destination")])


class Keyless(MemorySource):
    # A source whose second block has a record without the dataset's key.

    def read(self, ctx, pos, partition=None):
        yield fc.Block([{"id": 1}], cursor={"offset": 1})
        yield fc.Block([{"name": "no key"}], cursor={"offset": 2})


keyless = fc.Dataset("keyless", source=Keyless([], key="id"), key="id", change=fc.Full())
keyless_flow = fc.Flow("keyless-copy", keyless, to=[MemoryDestination("keyless-copy-destination")])


class Slow(MemorySource):
    # A source that gives its first block at once and its next a second later.

    def read(self, ctx, pos, partition=None):
        import time

        for number, block in enumerate(super().read(ctx, pos, partition)):
            if number:
                time.sleep(1)
            yield block


slow = fc.Dataset("slow", source=Slow([{"id": 1}, {"id": 2}], key="id", block_size=1), key="id", change=fc.Full())
slow_flow = fc.Flow("slow-copy", slow, to=[MemoryDestination("slow-copy-destination")])
"""


@dataclass(frozen=True)
class Ended:
    state: str
    records_read: int | None


@dataclass(frozen=True)
class Data:
    data: bytes


@pytest.fixture
def recorded(record_package: Callable[[str], HostedCode]) -> HostedCode:
    """A package of a name of its own, its code written from `DATASETS`, recorded at version 1.0."""
    return record_package(DATASETS)


def claimed_read(store: Store, tenant: Context, package: str, dataset: str = "orders") -> ClaimedTask:
    """A run of the dataset's flow with a read of the whole dataset on version 1.0, claimed."""
    with store.transaction(tenant) as tx:
        flow_id = tx.fetch_one(Id, _ENTRY, {"name": f"{package}.{dataset}-copy"})
        dataset_id = tx.fetch_one(Id, _ENTRY, {"name": f"{package}.{dataset}"})
        assert flow_id is not None and dataset_id is not None
        partition = ensure_partition(tx, dataset_id.id, parse_scheme(""), {})
        run_id = add_run(tx, NewRun(flow_id=flow_id.id, started_by="backfill"))
        assert run_id is not None
        start_run(tx, run_id)
        add_task(tx, NewTask("read", flow_id.id, "1.0", run_id=run_id, partition_id=partition.id))
        claimed = claim(tx, default_settings())
    assert claimed is not None
    return claimed


@dataclass(frozen=True)
class Id:
    id: UUID


_ENTRY = "SELECT id FROM fcon.catalog_entry WHERE tenant_id = %(tenant_id)s AND name = %(name)s"
_ENDED = "SELECT state, records_read FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s"
_OPEN_RECORDS = """
    SELECT block.data FROM fcon.record_block AS block
    JOIN fcon.version AS version ON version.tenant_id = block.tenant_id AND version.id = block.version_id
    WHERE block.tenant_id = %(tenant_id)s AND version.tenant_id = %(tenant_id)s AND version.dataset_id = %(dataset_id)s
        AND version.state = 'open' AND block.kind = 'records'
"""


@pytest.fixture
def host(recorded: HostedCode) -> Iterator[Host]:
    """A host of the recorded package's code, stopped after the test."""
    started = start_host(recorded)
    yield started
    started.stop()


def stored_ids(store: Store, tenant: Context, package: str, dataset: str = "orders") -> list[object]:
    """The ids of the records in the open versions of the package's dataset, read and not yet sealed."""
    with store.transaction(tenant) as tx:
        dataset_id = tx.fetch_one(Id, _ENTRY, {"name": f"{package}.{dataset}"})
        assert dataset_id is not None
        blocks = tx.fetch_all(Data, _OPEN_RECORDS, {"dataset_id": dataset_id.id})
    return sorted(record.fields["id"] for block in blocks for record in decode_records(block.data))


def test_a_read_writes_the_hosts_blocks_and_ends_done_with_its_count(
    store: Store, tenant: Context, recorded: HostedCode, host: Host
):
    claimed = claimed_read(store, tenant, recorded.hosted.package)

    run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": claimed.id})
    assert ended == Ended("done", 3)
    assert stored_ids(store, tenant, recorded.hosted.package) == [1, 2, 3]


@pytest.mark.parametrize(("dataset", "state"), [("busy", "queued"), ("refused", "failed")])
def test_a_read_whose_source_fails_is_cleaned_up_and_tried_again_or_failed_as_classed(
    store: Store, tenant: Context, recorded: HostedCode, host: Host, dataset: str, state: str
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, dataset)

    run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": claimed.id})
    assert ended == Ended(state, None)
    assert stored_ids(store, tenant, recorded.hosted.package, dataset) == []


def test_a_worker_that_lost_its_claim_writes_no_block(
    store: Store, tenant: Context, recorded: HostedCode, host: Host, force_task: Callable[..., None]
):
    claimed = claimed_read(store, tenant, recorded.hosted.package)
    force_task(tenant, claimed.id, claim_token=new_id())  # another worker claimed it since

    with pytest.raises(LeaseLostError):
        run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    assert stored_ids(store, tenant, recorded.hosted.package) == []


def test_what_the_connector_logs_goes_to_the_workers_log(
    store: Store, tenant: Context, recorded: HostedCode, host: Host, caplog: pytest.LogCaptureFixture
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, "chatty")
    caplog.set_level(logging.INFO, logger="fcon.worker")

    run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    assert "reading 1 records" in caplog.text


@dataclass(frozen=True)
class Attempt:
    outcome: str
    error_message: str | None


_ATTEMPTS = """
    SELECT outcome, error_message FROM fcon.task_attempt WHERE tenant_id = %(tenant_id)s AND task_id = %(id)s
"""


@pytest.mark.parametrize("dataset", ["crashing", "rude"])  # ends its process; breaks the protocol
def test_a_read_whose_host_crashes_is_cleaned_up_and_tried_again(
    store: Store, tenant: Context, recorded: HostedCode, host: Host, dataset: str
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, dataset)

    run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": claimed.id})
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
    assert ended == Ended("queued", None)
    assert attempts == [Attempt("retried", "its package crashed")]
    assert stored_ids(store, tenant, recorded.hosted.package, dataset) == []


def test_a_read_given_up_writes_nothing_when_its_host_is_killed(
    store: Store, tenant: Context, recorded: HostedCode, host: Host
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, "crashing")
    given_up = threading.Event()
    given_up.set()  # the lease's renewals failed for 20 s, and the host was killed

    run_read(store, tenant, RunningTask(claimed, default_settings(), given_up), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": claimed.id})
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
    assert (ended, attempts) == (Ended("claimed", None), [])


def test_a_read_of_a_slice_being_read_already_is_tried_again_later(
    store: Store, tenant: Context, recorded: HostedCode, host: Host
):
    first = claimed_read(store, tenant, recorded.hosted.package)
    run_read(store, tenant, RunningTask(first, default_settings()), host)  # done, its versions open until sealed
    second = claimed_read(store, tenant, recorded.hosted.package)

    run_read(store, tenant, RunningTask(second, default_settings()), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": second.id})
        [attempt] = tx.fetch_all(Attempt, _ATTEMPTS, {"id": second.id})
    assert ended == Ended("queued", None)
    assert attempt.outcome == "retried"
    assert attempt.error_message is not None and "is being read already" in attempt.error_message


def test_a_read_whose_host_crashes_a_third_time_fails(
    store: Store, tenant: Context, recorded: HostedCode, host: Host, force_task: Callable[..., None]
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, "crashing")
    force_task(tenant, claimed.id, host_crash_count=2)

    run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": claimed.id})
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
    assert ended == Ended("failed", None)
    assert attempts == [Attempt("failed", "its package crashed three times")]


@dataclass(frozen=True)
class Tries:
    state: str
    tries_spent: int


@pytest.mark.parametrize(("dataset", "tries_spent"), [("hanging", 1), ("moving", 0)])
def test_a_read_stopped_over_its_time_limit_is_tried_again_spending_a_try_only_when_stuck(
    store: Store, tenant: Context, recorded: HostedCode, host: Host, dataset: str, tries_spent: int
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, dataset)
    task = RunningTask(claimed, default_settings())
    timer = threading.Timer(1.0, lambda: (task.over_time.set(), host.kill()))  # as the supervisor stops it
    timer.start()

    run_read(store, tenant, task, host)

    with store.transaction(tenant) as tx:
        tries = tx.fetch_one(
            Tries,
            "SELECT state, tries_spent FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s",
            {"id": claimed.id},
        )
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
    assert tries == Tries("queued", tries_spent)
    assert attempts == [Attempt("retried", "over its time limit")]
    assert stored_ids(store, tenant, recorded.hosted.package, dataset) == []


def test_a_read_whose_cancel_is_asked_for_ends_cancelled_after_its_current_block(
    store: Store, tenant: Context, recorded: HostedCode, host: Host, force_task: Callable[..., None]
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, "moving")  # it hangs after its first block
    force_task(tenant, claimed.id, is_cancel_requested=True)

    run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": claimed.id})
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
    assert ended == Ended("cancelled", None)
    assert attempts == [Attempt("cancelled", None)]
    assert stored_ids(store, tenant, recorded.hosted.package, "moving") == []
    assert host.is_spent


@dataclass(frozen=True)
class Spent:
    tries_spent: int
    host_crash_count: int


_SPENT = "SELECT tries_spent, host_crash_count FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s"


def test_a_read_whose_host_did_not_start_is_tried_again_without_a_try_or_a_crash(
    store: Store, tenant: Context, recorded: HostedCode
):
    claimed = claimed_read(store, tenant, recorded.hosted.package)
    not_starting = start_host(replace(recorded, module=f"{recorded.module}_missing"))

    run_read(store, tenant, RunningTask(claimed, default_settings()), not_starting)
    not_starting.close()

    with store.transaction(tenant) as tx:
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
        spent = tx.fetch_one(Spent, _SPENT, {"id": claimed.id})
    assert attempts == [Attempt("retried", "its package failed to start")]
    assert spent == Spent(0, 0)


def test_a_read_whose_records_lack_the_key_fails_its_read_cleaned_up_its_host_not_reused(
    store: Store, tenant: Context, recorded: HostedCode, host: Host
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, "keyless")

    run_read(store, tenant, RunningTask(claimed, default_settings()), host)

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(Ended, _ENDED, {"id": claimed.id})
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
    assert ended == Ended("failed", None)
    assert attempts == [Attempt("failed", "a record has no id, the dataset's key")]
    assert stored_ids(store, tenant, recorded.hosted.package, "keyless") == []
    assert host.is_mid_read or host.is_spent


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


def test_a_read_whose_block_meets_a_database_error_is_cleaned_up_and_tried_again(
    store: Store, store_source: ConnectionSource, tenant: Context, recorded: HostedCode, host: Host
):
    claimed = claimed_read(store, tenant, recorded.hosted.package, "slow")
    flaky = Flaky(store_source)
    reading = threading.Thread(
        target=run_read,
        args=(Store(flaky, SystemClock(), new_id), tenant, RunningTask(claimed, default_settings()), host),
    )
    reading.start()
    deadline = time.monotonic() + 10
    while stored_ids(store, tenant, recorded.hosted.package, "slow") != [1] and time.monotonic() < deadline:
        time.sleep(0.02)
    flaky.failures = 1  # the database is down for the second block's transaction
    reading.join(10)

    with store.transaction(tenant) as tx:
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": claimed.id})
    assert attempts == [Attempt("retried", "the worker could not run it: the database could not do this")]
    assert stored_ids(store, tenant, recorded.hosted.package, "slow") == []
