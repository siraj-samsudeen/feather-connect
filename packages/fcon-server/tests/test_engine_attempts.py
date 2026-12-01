"""Ending an attempt (engine-core tasks 4.1 to 4.6, design decisions 1, 3 and 7).

A claim ends with an outcome (done, retried, failed), each leaving one row in `fcon.task_attempt`
and clearing the claim count; or it waits, spending no try and leaving no attempt row. Each move
is fenced by the claim's token. Every test starts with no other tenant's task queued.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from fcon_server.engine.attempts import finish
from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.settings import Settings
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

type ForceTask = Callable[..., None]  # the `force_task` fixture

SETTINGS = Settings(lease=timedelta(seconds=30), cap_per_flow=10)


@dataclass(frozen=True)
class TaskRow:
    state: str
    tries_spent: int
    claim_count: int
    not_before: datetime
    waiting_reason: str | None
    waits_for_task_id: UUID | None
    row_version: int


TASK_ROW = """
    SELECT state, tries_spent, claim_count, not_before, waiting_reason, waits_for_task_id, row_version
    FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


@dataclass(frozen=True)
class Attempt:
    claim_token: UUID
    attempt: int
    outcome: str
    error_class: str | None
    error_message: str | None
    started_at: datetime
    ended_at: datetime
    created_by: str


ATTEMPTS = """
    SELECT claim_token, attempt, outcome, error_class, error_message, started_at, ended_at, created_by
    FROM fcon.task_attempt WHERE tenant_id = %(tenant_id)s AND task_id = %(task_id)s ORDER BY attempt
"""


def claimed_task(store: Store, tenant: Context, flow_id: UUID) -> ClaimedTask:
    """Adds a deliver task of the flow and claims it."""
    with store.transaction(tenant) as tx:
        add_task(tx, NewTask(kind="deliver", flow_id=flow_id, package_version="1.0.0", delivery_id=new_id()))
    with store.transaction(tenant) as tx:
        claimed = claim(tx, SETTINGS)
    assert claimed is not None
    return claimed


def read(store: Store, tenant: Context, task_id: UUID) -> TaskRow:
    with store.transaction(tenant) as tx:
        row = tx.fetch_one(TaskRow, TASK_ROW, {"id": task_id})
    assert row is not None
    return row


def attempts(store: Store, tenant: Context, task_id: UUID) -> list[Attempt]:
    with store.transaction(tenant) as tx:
        return tx.fetch_all(Attempt, ATTEMPTS, {"task_id": task_id})


# -- done (task 4.1) ---------------------------------------------------------------


def test_a_finish_records_its_attempt_as_done(store: Store, tenant: Context, flow_id: UUID):
    claimed = claimed_task(store, tenant, flow_id)

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    [attempt] = attempts(store, tenant, claimed.id)
    assert (attempt.claim_token, attempt.attempt, attempt.outcome, attempt.error_class, attempt.created_by) == (
        claimed.claim_token,
        1,
        "done",
        None,
        "system:engine",
    )


def test_a_finishs_attempt_runs_from_its_claim_to_its_end(store: Store, tenant: Context, flow_id: UUID):
    claimed = claimed_task(store, tenant, flow_id)

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    [attempt] = attempts(store, tenant, claimed.id)
    assert claimed.claimed_at == attempt.started_at <= attempt.ended_at


def test_a_finish_clears_the_claim_count(store: Store, tenant: Context, flow_id: UUID):
    claimed = claimed_task(store, tenant, flow_id)

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert read(store, tenant, claimed.id).claim_count == 0
