"""Adding tasks and runs, and the unique indexes that keep each one once (engine-core tasks 1.2 to 1.4).

One open task per delivery; one open seal task per partition; the run keys; poll tasks keyed by
flow and interval time (#42 round 3).
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from fcon_server.engine.tasks import NewTask, add_task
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
