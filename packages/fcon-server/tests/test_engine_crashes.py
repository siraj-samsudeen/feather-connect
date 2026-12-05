"""Host crashes counted on the task (engine-workers, design decision 4).

The transaction that ends a crashed attempt raises the task's `host_crash_count`: under three
the attempt is a retry with a passing error "its package crashed", at three the task fails with
a lasting error "its package crashed three times". Every test starts with no other tenant's
task queued (`empty_queue`).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from fcon_server.engine.attempts import end_crashed
from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.errors import LeaseLostError
from fcon_server.engine.runs import NewRun, add_run, start_run
from fcon_server.engine.settings import default_settings
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]


@dataclass(frozen=True)
class Crashed:
    state: str
    host_crash_count: int


@dataclass(frozen=True)
class Attempt:
    outcome: str
    error_message: str | None


_CRASHED = "SELECT state, host_crash_count FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s"
_ATTEMPTS = """
    SELECT outcome, error_message FROM fcon.task_attempt WHERE tenant_id = %(tenant_id)s AND task_id = %(id)s
    ORDER BY attempt
"""


def queued_read(store: Store, tenant: Context, flow_id: UUID, partition_id: UUID) -> UUID:
    with store.transaction(tenant) as tx:
        run_id = add_run(tx, NewRun(flow_id=flow_id, started_by="backfill"))
        assert run_id is not None
        start_run(tx, run_id)
        task_id = add_task(tx, NewTask("read", flow_id, "1.0", run_id=run_id, partition_id=partition_id))
    assert task_id is not None
    return task_id


def claimed_now(store: Store, tenant: Context, force_task: Callable[..., None], task_id: UUID) -> ClaimedTask:
    """The task claimed again, its wait before the next try skipped."""
    force_task(tenant, task_id, not_before=datetime.now(UTC) - timedelta(minutes=1))
    with store.transaction(tenant) as tx:
        claimed = claim(tx, default_settings())
    assert claimed is not None and claimed.id == task_id
    return claimed


def test_a_task_whose_host_crashes_three_times_fails(
    store: Store,
    tenant: Context,
    flow_id: UUID,
    new_partition: Callable[[Context], UUID],
    force_task: Callable[..., None],
):
    task_id = queued_read(store, tenant, flow_id, new_partition(tenant))
    states: list[Crashed | None] = []

    for _ in range(3):
        claimed = claimed_now(store, tenant, force_task, task_id)
        with store.transaction(tenant) as tx:
            end_crashed(tx, claimed, default_settings())
            states.append(tx.fetch_one(Crashed, _CRASHED, {"id": task_id}))

    with store.transaction(tenant) as tx:
        attempts = tx.fetch_all(Attempt, _ATTEMPTS, {"id": task_id})
    assert states == [Crashed("queued", 1), Crashed("queued", 2), Crashed("failed", 3)]
    assert attempts == [
        Attempt("retried", "its package crashed"),
        Attempt("retried", "its package crashed"),
        Attempt("failed", "its package crashed three times"),
    ]


def test_a_crash_of_a_task_whose_claim_is_lost_is_not_counted(
    store: Store,
    tenant: Context,
    flow_id: UUID,
    new_partition: Callable[[Context], UUID],
    force_task: Callable[..., None],
):
    task_id = queued_read(store, tenant, flow_id, new_partition(tenant))
    claimed = claimed_now(store, tenant, force_task, task_id)
    force_task(tenant, task_id, claim_token=new_id())

    with pytest.raises(LeaseLostError), store.transaction(tenant) as tx:
        end_crashed(tx, claimed, default_settings())

    with store.transaction(tenant) as tx:
        assert tx.fetch_one(Crashed, _CRASHED, {"id": task_id}) == Crashed("claimed", 0)
