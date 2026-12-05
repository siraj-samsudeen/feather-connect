"""A read task's end (engine-workers, design decision 7): done, with the read's counts on the task.

The counts go on the task in the transaction that finishes it, fenced by the claim's token like
every other end. Every test starts with no other tenant's task queued (`empty_queue`).
"""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

import pytest

from fcon_server.data.reading import ReadCounts
from fcon_server.engine.attempts import PassingError, finish_read, retry
from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.runs import NewRun, add_run, start_run
from fcon_server.engine.settings import default_settings
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]


@dataclass(frozen=True)
class Ended:
    state: str
    counts: list[int | None]  # records read, unchanged, candidates


def claimed_read(store: Store, tenant: Context, flow_id: UUID, partition_id: UUID) -> ClaimedTask:
    with store.transaction(tenant) as tx:
        run_id = add_run(tx, NewRun(flow_id=flow_id, started_by="backfill"))
        assert run_id is not None
        start_run(tx, run_id)
        add_task(tx, NewTask("read", flow_id, "1.0", run_id=run_id, partition_id=partition_id))
        claimed = claim(tx, default_settings())
    assert claimed is not None
    return claimed


def test_a_finished_read_is_done_with_its_counts(
    store: Store, tenant: Context, flow_id: UUID, new_partition: Callable[[Context], UUID]
):
    claimed = claimed_read(store, tenant, flow_id, new_partition(tenant))

    with store.transaction(tenant) as tx:
        finish_read(tx, claimed, ReadCounts(records_read=3, unchanged=1, candidates=2))

    with store.transaction(tenant) as tx:
        ended = tx.fetch_one(
            Ended,
            "SELECT state, ARRAY[records_read, records_unchanged, records_candidate] AS counts FROM fcon.task"
            " WHERE tenant_id = %(tenant_id)s AND id = %(id)s",
            {"id": claimed.id},
        )
    assert ended == Ended("done", [3, 1, 2])


@dataclass(frozen=True)
class Tries:
    state: str
    tries_spent: int


def test_a_retry_that_spends_no_try_leaves_the_tries_spent(
    store: Store, tenant: Context, flow_id: UUID, new_partition: Callable[[Context], UUID]
):
    """Engine-workers decision 3: a read over its time limit that was still moving its cursor spends no try."""
    claimed = claimed_read(store, tenant, flow_id, new_partition(tenant))

    with store.transaction(tenant) as tx:
        retry(tx, claimed, default_settings(), PassingError("over its time limit", spends_try=False))

    with store.transaction(tenant) as tx:
        tries = tx.fetch_one(
            Tries,
            "SELECT state, tries_spent FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s",
            {"id": claimed.id},
        )
    assert tries == Tries("queued", 0)
