"""The sweeper's jobs (engine-core tasks 8.1 to 8.4; #42 round 3).

Each job scans every tenant's rows through the store's one way across tenants, then writes each
row it found in a transaction of that row's tenant: it reclaims expired leases, catches missed
wakes and closes day runs whose day has ended. Every job is safe to run twice. The scans see other
tests' rows too, so each test looks only at its own tenant's. Every test starts with no other
tenant's task queued.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.runs import NewRun, add_run
from fcon_server.engine.settings import default_settings
from fcon_server.engine.sweeper import reclaim_expired_leases
from fcon_server.engine.tasks import NewTask, TaskKind, add_task
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

type ForceTask = Callable[..., None]  # the `force_task` and `force_run` fixtures

SCHEDULED = datetime(2026, 12, 2, 6, tzinfo=UTC)
SETTINGS = default_settings()
EXPIRED = datetime.now(UTC) - timedelta(hours=1)


@dataclass(frozen=True)
class TaskRow:
    state: str
    claim_count: int
    updated_by: str
    row_version: int


TASK_ROW = """
    SELECT state, claim_count, updated_by, row_version FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


@dataclass(frozen=True)
class RunRow:
    state: str


RUN_ROW = "SELECT state FROM fcon.run WHERE tenant_id = %(tenant_id)s AND id = %(id)s"


def read_task(store: Store, tenant: Context, task_id: UUID) -> TaskRow:
    with store.transaction(tenant) as tx:
        row = tx.fetch_one(TaskRow, TASK_ROW, {"id": task_id})
    assert row is not None
    return row


def read_run(store: Store, tenant: Context, run_id: UUID) -> RunRow:
    with store.transaction(tenant) as tx:
        row = tx.fetch_one(RunRow, RUN_ROW, {"id": run_id})
    assert row is not None
    return row


def a_run(store: Store, tenant: Context, flow_id: UUID) -> UUID:
    """Adds a queued scheduled run of the flow and gives its id."""
    with store.transaction(tenant) as tx:
        run_id = add_run(tx, NewRun(flow_id=flow_id, started_by="schedule", scheduled_at=SCHEDULED))
    assert run_id is not None
    return run_id


def add(store: Store, tenant: Context, flow_id: UUID, kind: TaskKind = "deliver", run_id: UUID | None = None) -> UUID:
    """Adds a queued task of the flow, a deliver task unless `kind` says otherwise, and gives its id."""
    delivery_id = new_id() if kind == "deliver" else None
    task = NewTask(kind=kind, flow_id=flow_id, package_version="1.0.0", run_id=run_id, delivery_id=delivery_id)
    with store.transaction(tenant) as tx:
        task_id = add_task(tx, task)
    assert task_id is not None
    return task_id


def claim_one(store: Store, tenant: Context) -> ClaimedTask:
    with store.transaction(tenant) as tx:
        claimed = claim(tx, SETTINGS)
    assert claimed is not None
    return claimed


def expired(store: Store, tenant: Context, force_task: ForceTask, task_id: UUID, **columns: object) -> None:
    """Claims the task `task_id`, the only one queued, and ends its lease an hour ago; `columns` sets more."""
    claimed = claim_one(store, tenant)
    assert claimed.id == task_id
    force_task(tenant, task_id, lease_ends_at=EXPIRED, **columns)


# -- reclaiming expired leases (task 8.1) ------------------------------------------


def test_a_task_whose_lease_expired_is_queued_again(
    store: Store, tenant: Context, flow_id: UUID, force_task: ForceTask
):
    task_id = add(store, tenant, flow_id)
    expired(store, tenant, force_task, task_id)

    reclaim_expired_leases(store, tenant)

    assert read_task(store, tenant, task_id).state == "queued"


def test_a_reclaim_keeps_the_claim_count(store: Store, tenant: Context, flow_id: UUID, force_task: ForceTask):
    task_id = add(store, tenant, flow_id)
    expired(store, tenant, force_task, task_id, claim_count=2)

    reclaim_expired_leases(store, tenant)

    assert read_task(store, tenant, task_id).claim_count == 2


def test_a_reclaim_is_an_update_by_the_engine(store: Store, tenant: Context, flow_id: UUID, force_task: ForceTask):
    task_id = add(store, tenant, flow_id)
    expired(store, tenant, force_task, task_id)
    before = read_task(store, tenant, task_id)

    reclaim_expired_leases(store, tenant)

    row = read_task(store, tenant, task_id)
    assert (row.updated_by, row.row_version) == ("system:engine", before.row_version + 1)


def test_a_task_whose_lease_has_not_ended_is_left_claimed(store: Store, tenant: Context, flow_id: UUID):
    task_id = add(store, tenant, flow_id)
    claim_one(store, tenant)

    reclaim_expired_leases(store, tenant)

    assert read_task(store, tenant, task_id).state == "claimed"


def test_a_task_whose_lease_expired_at_its_third_claim_fails(
    store: Store, tenant: Context, flow_id: UUID, force_task: ForceTask
):
    task_id = add(store, tenant, flow_id)
    expired(store, tenant, force_task, task_id, claim_count=3)

    reclaim_expired_leases(store, tenant)

    assert read_task(store, tenant, task_id).state == "failed"


def test_a_read_failed_by_the_reclaim_fails_its_run(
    store: Store, tenant: Context, flow_id: UUID, force_task: ForceTask, force_run: ForceTask
):
    run_id = a_run(store, tenant, flow_id)
    force_run(tenant, run_id, state="running")
    read = add(store, tenant, flow_id, kind="read", run_id=run_id)
    expired(store, tenant, force_task, read, claim_count=3)

    reclaim_expired_leases(store, tenant)

    assert read_run(store, tenant, run_id).state == "failed"
