"""The list of workers (engine-workers, design decisions 5 and 6).

Workers not stopped, those silent for 30 s shown as gone, and the package versions queued reads
need that no live worker hosts.

`fcon workers` prints it; the workers page will show the same. Each test has a tenant of its own.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from fcon_server.engine.runs import NewRun, add_run
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.tables import CATALOG_ENTRY, PACKAGE_VERSION
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Caller, Role
from fcon_server.worker.heartbeats import Hosted, beat, start_worker, stop_worker
from fcon_server.worker.listing import list_workers

pytestmark = pytest.mark.database

ORDERS_1 = Hosted("orders", "1.0")


def viewer(context: Context) -> Caller:
    return Caller(context, Role.VIEWER)


@pytest.fixture
def queue_read(store: Store, new_partition: Callable[[Context], UUID]) -> Callable[[Context, Hosted], None]:
    """A queuer of reads: each a run of a flow of the package, recorded at that version, with its read task queued."""

    def queue(context: Context, hosted: Hosted) -> None:
        """Records the package version with one flow, and queues a run of it with a read on that version."""
        partition_id = new_partition(context)
        with store.transaction(context) as tx:
            version = tx.insert(PACKAGE_VERSION, {**asdict(hosted), "checksum": "0" * 64})
            entry = {"kind": "flow", "name": f"{hosted.package}.copy-{hosted.version}", "package": hosted.package}
            flow = tx.insert(CATALOG_ENTRY, {**entry, "package_version_id": version["id"], "is_in_code": True})
            flow_id = UUID(str(flow["id"]))
            run_id = add_run(tx, NewRun(flow_id=flow_id, started_by="backfill"))
            read = NewTask("read", flow_id, hosted.version, run_id=run_id, partition_id=partition_id)
            add_task(tx, read)

    return queue


def test_a_started_worker_is_listed_with_what_it_hosts(store: Store, tenant: Context):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))

    [listed] = list_workers(store, viewer(tenant)).workers

    assert (listed.id, listed.code_version, listed.hosts, listed.is_gone) == (worker_id, "0.0.0", (ORDERS_1,), False)
    assert abs(datetime.now(UTC) - listed.last_heard_at) < timedelta(seconds=5)


def test_a_worker_silent_for_over_half_a_minute_is_shown_as_gone(
    store: Store, tenant: Context, force_worker: Callable[..., None]
):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))
    force_worker(tenant, worker_id, last_heard_at=datetime.now(UTC) - timedelta(seconds=31))

    [listed] = list_workers(store, viewer(tenant)).workers

    assert listed.is_gone


def test_a_heartbeat_shows_the_worker_heard_from_now(store: Store, tenant: Context, force_worker: Callable[..., None]):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))
    force_worker(tenant, worker_id, last_heard_at=datetime.now(UTC) - timedelta(seconds=31))

    beat(store, tenant, worker_id, {ORDERS_1: "running"})

    [listed] = list_workers(store, viewer(tenant)).workers
    assert not listed.is_gone


def test_a_stopped_worker_is_no_longer_listed(store: Store, tenant: Context):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))

    stop_worker(store, tenant, worker_id)

    assert list_workers(store, viewer(tenant)).workers == ()


def test_a_version_queued_reads_need_and_no_worker_hosts_is_pointed_out(
    store: Store, tenant: Context, queue_read: Callable[[Context, Hosted], None]
):
    queue_read(tenant, ORDERS_1)
    start_worker(store, tenant, "0.0.0", (Hosted("orders", "2.0"),))

    assert list_workers(store, viewer(tenant)).unhosted == (ORDERS_1,)


def test_a_started_worker_shows_its_hosts_running(store: Store, tenant: Context):
    start_worker(store, tenant, "0.0.0", (ORDERS_1,))

    [listed] = list_workers(store, viewer(tenant)).workers

    assert listed.states == {ORDERS_1: "running"}


def test_a_heartbeat_shows_the_state_of_each_host(store: Store, tenant: Context):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1, Hosted("orders", "2.0")))

    beat(store, tenant, worker_id, {ORDERS_1: "failing", Hosted("orders", "2.0"): "starting"})

    [listed] = list_workers(store, viewer(tenant)).workers
    assert listed.hosts == (ORDERS_1, Hosted("orders", "2.0"))
    assert listed.states == {ORDERS_1: "failing", Hosted("orders", "2.0"): "starting"}


@dataclass(frozen=True)
class WorkerId:
    id: UUID


def test_rows_of_workers_stopped_or_gone_for_over_a_week_are_removed_when_a_worker_starts(
    store: Store, tenant: Context, force_worker: Callable[..., None]
):
    long_ago, days_ago = datetime.now(UTC) - timedelta(days=8), datetime.now(UTC) - timedelta(days=6)
    stopped_long_ago, gone_long_ago, stopped_days_ago = (start_worker(store, tenant, "0.0.0", ()) for _ in range(3))
    force_worker(tenant, stopped_long_ago, stopped_at=long_ago)
    force_worker(tenant, gone_long_ago, last_heard_at=long_ago)
    force_worker(tenant, stopped_days_ago, stopped_at=days_ago)

    started = start_worker(store, tenant, "0.0.0", ())

    with store.transaction(tenant) as tx:
        rows = tx.fetch_all(WorkerId, "SELECT id FROM fcon.worker WHERE tenant_id = %(tenant_id)s ORDER BY id", {})
    assert {row.id for row in rows} == {stopped_days_ago, started}
