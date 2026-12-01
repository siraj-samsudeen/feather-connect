"""Adding tasks and runs, and the unique indexes that keep each one once (engine-core tasks 1.2 to 1.4).

One open task per delivery; one open seal task per partition; the run keys; poll tasks keyed by
flow and interval time (#42 round 3).
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
import pytest

from fcon_server.engine.tasks import NewTask, add_seal_task, add_task
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store

pytestmark = pytest.mark.database

type ForceTask = Callable[..., None]  # the `force_task` fixture

LATER = datetime.now(UTC) + timedelta(days=1)
OPEN = {
    "queued": {},
    "claimed": {"claim_token": new_id(), "lease_ends_at": LATER},
    "waiting": {"waiting_reason": "budget"},
}


def deliver_task() -> NewTask:
    return NewTask(kind="deliver", flow_id=new_id(), package_version="1.0.0", delivery_id=new_id())


@pytest.mark.parametrize("state", OPEN)
def test_a_second_open_task_for_a_delivery_goes_in_no_more(
    store: Store, tenant: Context, force_task: ForceTask, state: str
):
    task = deliver_task()
    with store.transaction(tenant) as tx:
        first = add_task(tx, task)
    assert first is not None
    force_task(tenant, first, state=state, **OPEN[state])

    with store.transaction(tenant) as tx:
        second = add_task(tx, task)

    assert second is None


@pytest.mark.parametrize("state", ["done", "failed", "cancelled"])
def test_a_task_for_a_delivery_whose_task_ended_goes_in(
    store: Store, tenant: Context, force_task: ForceTask, state: str
):
    task = deliver_task()
    with store.transaction(tenant) as tx:
        first = add_task(tx, task)
    assert first is not None
    force_task(tenant, first, state=state)

    with store.transaction(tenant) as tx:
        second = add_task(tx, task)

    assert second not in (None, first)


@pytest.fixture
def run_id(database_url: str, tenant: Context) -> UUID:
    """A queued scheduled run of the test's tenant, written by hand."""
    run_id, now = new_id(), datetime.now(UTC)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO fcon.run (tenant_id, id, flow_id, started_by, state, scheduled_at,"
            " created_at, created_by, updated_at, updated_by, row_version)"
            " VALUES (%s, %s, %s, 'schedule', 'queued', %s, %s, 'system:test', %s, 'system:test', 1)",
            [tenant.tenant_id, run_id, new_id(), now, now, now],
        )
    return run_id


def seal_task(run_id: UUID) -> NewTask:
    return NewTask(kind="seal", flow_id=new_id(), package_version="1.0.0", run_id=run_id, partition_id=new_id())


@pytest.mark.parametrize("state", ["queued", "waiting"])
def test_asking_for_a_second_seal_task_for_a_partition_gives_the_open_one(
    store: Store, tenant: Context, force_task: ForceTask, run_id: UUID, state: str
):
    task = seal_task(run_id)
    with store.transaction(tenant) as tx:
        first = add_seal_task(tx, task)
    force_task(tenant, first, state=state, **OPEN[state])

    with store.transaction(tenant) as tx:
        second = add_seal_task(tx, task)

    assert second == first


@pytest.mark.parametrize("state", ["claimed", "done", "failed", "cancelled"])
def test_a_seal_task_for_a_partition_whose_seal_task_is_not_queued_or_waiting_goes_in(
    store: Store, tenant: Context, force_task: ForceTask, run_id: UUID, state: str
):
    task = seal_task(run_id)
    with store.transaction(tenant) as tx:
        first = add_seal_task(tx, task)
    force_task(tenant, first, state=state, **OPEN.get(state, {}))

    with store.transaction(tenant) as tx:
        second = add_seal_task(tx, task)

    assert second != first
