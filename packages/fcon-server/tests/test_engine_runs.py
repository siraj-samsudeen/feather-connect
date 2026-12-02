"""Runs (engine-core tasks 6.1 to 6.7, design decision 5; #42 round 3's run states).

A run is added queued, skipped with its reason, or, for a day's run, running. It goes running at
its first plan claim and finishes in the transaction that makes its last plan, read or seal task
terminal, with the run's row locked first. Every test starts with no other tenant's task queued.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

import pytest

from fcon_server.engine.runs import NewRun, add_run
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

type ForceTask = Callable[..., None]  # the `force_task` and `force_run` fixtures

SCHEDULED = datetime(2026, 12, 2, 6, tzinfo=UTC)


@dataclass(frozen=True)
class RunRow:
    state: str
    skip_reason: str | None


RUN_ROW = "SELECT state, skip_reason FROM fcon.run WHERE tenant_id = %(tenant_id)s AND id = %(id)s"


def read_run(store: Store, tenant: Context, run_id: UUID) -> RunRow:
    with store.transaction(tenant) as tx:
        row = tx.fetch_one(RunRow, RUN_ROW, {"id": run_id})
    assert row is not None
    return row


def added(store: Store, tenant: Context, run: NewRun) -> UUID:
    """Adds `run` and gives its id."""
    with store.transaction(tenant) as tx:
        run_id = add_run(tx, run)
    assert run_id is not None
    return run_id


# -- creating a run (task 6.1) -------------------------------------------------------


def test_a_run_is_added_queued(store: Store, tenant: Context, flow_id: UUID):
    run_id = added(store, tenant, NewRun(flow_id=flow_id, started_by="schedule", scheduled_at=SCHEDULED))

    assert read_run(store, tenant, run_id) == RunRow("queued", None)


def test_a_skipped_run_is_added_with_its_reason(store: Store, tenant: Context, flow_id: UUID):
    run = NewRun(flow_id=flow_id, started_by="schedule", scheduled_at=SCHEDULED, skip_reason="previous run still going")

    run_id = added(store, tenant, run)

    assert read_run(store, tenant, run_id) == RunRow("skipped", "previous run still going")


def test_a_days_run_is_added_running(store: Store, tenant: Context, flow_id: UUID):
    run = NewRun(flow_id=flow_id, started_by="day", day=date(2026, 12, 2), time_zone="Europe/Paris")

    run_id = added(store, tenant, run)

    assert read_run(store, tenant, run_id).state == "running"
