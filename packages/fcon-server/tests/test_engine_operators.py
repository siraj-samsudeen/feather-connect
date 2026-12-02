"""An operator's cancel and retry of a task (engine-core tasks 5.1 and 5.2, design decision 3).

A queued or waiting task is cancelled at once; a claimed one gets its flag, and its worker ends
it as cancelled. An operator's retry requeues a failed deliver task, or a failed seal task of a
day's run still open. Both go through the store's helpers, with their audit record, at the row
version the operator read. Every test starts with no other tenant's task queued.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import pytest

from fcon_server.engine.attempts import finish_cancelled
from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.errors import StateMoveError
from fcon_server.engine.operators import cancel_task
from fcon_server.engine.settings import default_settings
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.errors import NotFoundError
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

type ForceTask = Callable[..., None]  # the `force_task` fixture

SETTINGS = default_settings()


@dataclass(frozen=True)
class TaskRow:
    state: str
    waiting_reason: str | None
    is_cancel_requested: bool
    not_before: datetime
    row_version: int


TASK_ROW = """
    SELECT state, waiting_reason, is_cancel_requested, not_before, row_version
    FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


@dataclass(frozen=True)
class Audit:
    action: str
    created_by: str


AUDITS = """
    SELECT action, created_by FROM fcon.audit
    WHERE tenant_id = %(tenant_id)s AND table_name = 'fcon.task' AND row_key = %(row_key)s
"""


@dataclass(frozen=True)
class Outcome:
    outcome: str


OUTCOMES = "SELECT outcome FROM fcon.task_attempt WHERE tenant_id = %(tenant_id)s AND task_id = %(task_id)s"


def deliver_task(store: Store, tenant: Context, flow_id: UUID) -> UUID:
    """Adds a queued deliver task of the flow and gives its id."""
    with store.transaction(tenant) as tx:
        task_id = add_task(tx, NewTask(kind="deliver", flow_id=flow_id, package_version="1.0.0", delivery_id=new_id()))
    assert task_id is not None
    return task_id


def claimed_task(store: Store, tenant: Context, flow_id: UUID) -> ClaimedTask:
    """Adds a deliver task of the flow and claims it."""
    deliver_task(store, tenant, flow_id)
    with store.transaction(tenant) as tx:
        claimed = claim(tx, SETTINGS)
    assert claimed is not None
    return claimed


def read(store: Store, tenant: Context, task_id: UUID) -> TaskRow:
    with store.transaction(tenant) as tx:
        row = tx.fetch_one(TaskRow, TASK_ROW, {"id": task_id})
    assert row is not None
    return row


def cancel(store: Store, tenant: Context, task_id: UUID) -> None:
    """Cancels the task at the row version it is at now, as an operator who just read it."""
    row_version = read(store, tenant, task_id).row_version
    with store.transaction(tenant) as tx:
        cancel_task(tx, task_id, row_version)


# -- cancelling (task 5.1) -----------------------------------------------------------


def test_a_queued_task_is_cancelled_at_once(store: Store, tenant: Context, flow_id: UUID):
    task_id = deliver_task(store, tenant, flow_id)

    cancel(store, tenant, task_id)

    assert read(store, tenant, task_id).state == "cancelled"


def test_a_waiting_task_is_cancelled_at_once(store: Store, tenant: Context, flow_id: UUID, force_task: ForceTask):
    task_id = deliver_task(store, tenant, flow_id)
    force_task(tenant, task_id, state="waiting", waiting_reason="budget")

    cancel(store, tenant, task_id)

    row = read(store, tenant, task_id)
    assert (row.state, row.waiting_reason) == ("cancelled", None)


def test_a_claimed_task_is_flagged_to_cancel(store: Store, tenant: Context, flow_id: UUID):
    claimed = claimed_task(store, tenant, flow_id)

    cancel(store, tenant, claimed.id)

    row = read(store, tenant, claimed.id)
    assert (row.state, row.is_cancel_requested) == ("claimed", True)


def test_its_worker_ends_a_flagged_task_as_cancelled(store: Store, tenant: Context, flow_id: UUID):
    claimed = claimed_task(store, tenant, flow_id)
    cancel(store, tenant, claimed.id)

    with store.transaction(tenant) as tx:
        finish_cancelled(tx, claimed)
        outcomes = tx.fetch_all(Outcome, OUTCOMES, {"task_id": claimed.id})

    assert (read(store, tenant, claimed.id).state, outcomes) == ("cancelled", [Outcome("cancelled")])


def test_a_cancel_is_audited(store: Store, tenant: Context, flow_id: UUID):
    task_id = deliver_task(store, tenant, flow_id)

    cancel(store, tenant, task_id)

    with store.transaction(tenant) as tx:
        audits = tx.fetch_all(Audit, AUDITS, {"row_key": str(task_id)})
    assert audits == [Audit("update", tenant.actor)]


@pytest.mark.parametrize("state", ["done", "failed", "cancelled"])
def test_an_ended_task_is_not_cancelled(
    store: Store, tenant: Context, flow_id: UUID, force_task: ForceTask, state: str
):
    task_id = deliver_task(store, tenant, flow_id)
    force_task(tenant, task_id, state=state)
    before = read(store, tenant, task_id)

    with pytest.raises(StateMoveError):
        cancel(store, tenant, task_id)

    assert read(store, tenant, task_id) == before


def test_cancelling_a_task_that_is_not_there_is_refused(store: Store, tenant: Context):
    with pytest.raises(NotFoundError), store.transaction(tenant) as tx:
        cancel_task(tx, new_id(), 1)
