"""A running task's lease renewal (engine-workers, design decision 3).

The task's thread renews its lease every `renew_every`, on a thread of its own, keeping the time
of the last good renewal by `time.monotonic()`. A renewal that fails is tried again at the next
tick; once the last good one is older than the lease less one renewal, or the claim is someone
else's, it gives the task up: it says so and calls its `give_up` (the supervisor kills the host).
These tests renew every 50 ms on a lease of 300 ms; every test starts with no other tenant's task
queued (`empty_queue`).
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.runs import NewRun, add_run, start_run
from fcon_server.engine.settings import default_settings
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.worker.renewal import Renewal

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

QUICK = replace(default_settings(), lease=timedelta(milliseconds=300), renew_every=timedelta(milliseconds=50))
WITHIN_S = 5


@dataclass(frozen=True)
class Lease:
    lease_ends_at: datetime


def claimed_task(store: Store, tenant: Context, flow_id: UUID, partition_id: UUID) -> ClaimedTask:
    with store.transaction(tenant) as tx:
        run_id = add_run(tx, NewRun(flow_id=flow_id, started_by="backfill"))
        assert run_id is not None
        start_run(tx, run_id)
        add_task(tx, NewTask("read", flow_id, "1.0", run_id=run_id, partition_id=partition_id))
        claimed = claim(tx, QUICK)
    assert claimed is not None
    return claimed


def lease_ends_at(store: Store, tenant: Context, task_id: UUID) -> datetime:
    with store.transaction(tenant) as tx:
        lease = tx.fetch_one(
            Lease,
            "SELECT lease_ends_at FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s",
            {"id": task_id},
        )
    assert lease is not None
    return lease.lease_ends_at


def test_a_running_tasks_lease_is_renewed(
    store: Store, tenant: Context, flow_id: UUID, new_partition: Callable[[Context], UUID]
):
    claimed = claimed_task(store, tenant, flow_id, new_partition(tenant))
    gave_up = threading.Event()

    renewal = Renewal(store, tenant, claimed, QUICK, gave_up.set)
    renewal.start()
    time.sleep(0.5)  # longer than the lease: only renewals keep it
    renewal.finish()

    assert lease_ends_at(store, tenant, claimed.id) > claimed.lease_ends_at + timedelta(milliseconds=300)
    assert not gave_up.is_set()
