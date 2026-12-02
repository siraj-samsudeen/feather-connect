"""Runs (engine-core tasks 6.1 to 6.7, design decision 5; #42 round 3's run states).

A run is added queued, skipped with its reason, or, for a day's run, running. It goes running at
its first plan claim and finishes in the transaction that makes its last plan, read or seal task
terminal, with the run's row locked first. Every test starts with no other tenant's task queued.
"""

import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

import psycopg
import pytest

from fcon_server.engine.attempts import LastingError, fail, finish
from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.operators import cancel_task
from fcon_server.engine.runs import NewRun, add_run, start_run
from fcon_server.engine.settings import default_settings
from fcon_server.engine.tasks import NewTask, TaskKind, add_task
from fcon_server.store.clock import FixedClock
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

type ForceTask = Callable[..., None]  # the `force_task` and `force_run` fixtures

SCHEDULED = datetime(2026, 12, 2, 6, tzinfo=UTC)
SETTINGS = default_settings()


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


def scheduled_run(store: Store, tenant: Context, flow_id: UUID) -> UUID:
    """Adds a queued scheduled run of the flow and gives its id."""
    return added(store, tenant, NewRun(flow_id=flow_id, started_by="schedule", scheduled_at=SCHEDULED))


def task_of(store: Store, tenant: Context, run_id: UUID, flow_id: UUID, kind: TaskKind = "plan") -> UUID:
    """Adds a queued task of the run, of `kind`, and gives its id."""
    with store.transaction(tenant) as tx:
        task_id = add_task(tx, NewTask(kind=kind, flow_id=flow_id, package_version="1.0.0", run_id=run_id))
    assert task_id is not None
    return task_id


def claim_one(store: Store, tenant: Context) -> ClaimedTask:
    with store.transaction(tenant) as tx:
        claimed = claim(tx, SETTINGS)
    assert claimed is not None
    return claimed


@dataclass(frozen=True)
class Version:
    row_version: int


def cancel(store: Store, tenant: Context, task_id: UUID) -> None:
    """Cancels the task as an operator who just read it."""
    with store.transaction(tenant) as tx:
        row = tx.fetch_one(
            Version,
            "SELECT row_version FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s",
            {"id": task_id},
        )
        assert row is not None
        cancel_task(tx, task_id, row.row_version)


def running_run(store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask) -> UUID:
    """Adds a scheduled run of the flow, running, and gives its id."""
    run_id = scheduled_run(store, tenant, flow_id)
    force_run(tenant, run_id, state="running")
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


# -- starting a run (task 6.2) -------------------------------------------------------


def test_a_run_goes_running_at_its_first_plan_claim(store: Store, tenant: Context, flow_id: UUID):
    run_id = scheduled_run(store, tenant, flow_id)
    task_of(store, tenant, run_id, flow_id)
    claimed = claim_one(store, tenant)

    with store.transaction(tenant) as tx:
        start_run(tx, run_id)

    assert (claimed.run_id, read_run(store, tenant, run_id).state) == (run_id, "running")


@pytest.mark.parametrize("state", ["running", "cancelled", "succeeded"])
def test_starting_a_run_no_longer_queued_leaves_it_as_it_is(
    store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask, state: str
):
    run_id = scheduled_run(store, tenant, flow_id)
    force_run(tenant, run_id, state=state)

    with store.transaction(tenant) as tx:
        start_run(tx, run_id)

    assert read_run(store, tenant, run_id).state == state


# -- finishing a run (task 6.3) ------------------------------------------------------


def test_a_run_succeeds_when_its_last_task_is_done(store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask):
    run_id = running_run(store, tenant, flow_id, force_run)
    task_of(store, tenant, run_id, flow_id, "read")
    claimed = claim_one(store, tenant)

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert read_run(store, tenant, run_id).state == "succeeded"


def test_a_run_stays_running_while_one_of_its_tasks_is_open(
    store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask
):
    run_id = running_run(store, tenant, flow_id, force_run)
    task_of(store, tenant, run_id, flow_id, "read")
    task_of(store, tenant, run_id, flow_id, "read")
    claimed = claim_one(store, tenant)

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert read_run(store, tenant, run_id).state == "running"


def test_a_run_fails_when_its_last_task_ends_after_one_failed(
    store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask, force_task: ForceTask
):
    run_id = running_run(store, tenant, flow_id, force_run)
    force_task(tenant, task_of(store, tenant, run_id, flow_id, "read"), state="failed")
    task_of(store, tenant, run_id, flow_id, "read")
    claimed = claim_one(store, tenant)

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert read_run(store, tenant, run_id).state == "failed"


def test_a_run_fails_when_its_last_task_fails(store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask):
    run_id = running_run(store, tenant, flow_id, force_run)
    task_of(store, tenant, run_id, flow_id, "read")
    claimed = claim_one(store, tenant)

    with store.transaction(tenant) as tx:
        fail(tx, claimed, LastingError("the source refused the sign-in"))

    assert read_run(store, tenant, run_id).state == "failed"


def test_a_run_finishes_when_its_last_task_is_cancelled(
    store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask, force_task: ForceTask
):
    run_id = running_run(store, tenant, flow_id, force_run)
    force_task(tenant, task_of(store, tenant, run_id, flow_id, "read"), state="failed")
    last = task_of(store, tenant, run_id, flow_id, "read")

    cancel(store, tenant, last)

    assert read_run(store, tenant, run_id).state == "failed"


def test_a_failed_run_is_final(store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask):
    run_id = running_run(store, tenant, flow_id, force_run)
    task_of(store, tenant, run_id, flow_id, "read")
    claimed = claim_one(store, tenant)
    force_run(tenant, run_id, state="failed")

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert read_run(store, tenant, run_id).state == "failed"


def test_a_deliver_task_does_not_hold_its_run_open(store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask):
    run_id = running_run(store, tenant, flow_id, force_run)
    task_of(store, tenant, run_id, flow_id, "read")
    claimed = claim_one(store, tenant)
    with store.transaction(tenant) as tx:
        add_task(
            tx, NewTask(kind="deliver", flow_id=flow_id, package_version="1.0.0", run_id=run_id, delivery_id=new_id())
        )

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert read_run(store, tenant, run_id).state == "succeeded"


def test_a_finished_run_is_logged_with_its_tenant_and_flow(
    store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask, caplog: pytest.LogCaptureFixture
):
    run_id = running_run(store, tenant, flow_id, force_run)
    task_of(store, tenant, run_id, flow_id, "read")
    claimed = claim_one(store, tenant)

    with caplog.at_level("INFO", logger="fcon.engine"), store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert [record.getMessage() for record in caplog.records if record.name == "fcon.engine"] == [
        f"tenant {tenant.tenant_id}: run {run_id} of flow {flow_id} succeeded"
    ]


# -- two last tasks ending at once (task 6.4) ----------------------------------------


class _OwnConnections:
    """A new connection per transaction, so two threads hold two transactions; a lock waited on over 10 s fails."""

    def __init__(self, url: str) -> None:
        self.url = url

    @contextmanager
    def connection(self) -> Generator[psycopg.Connection[tuple[object, ...]]]:
        with psycopg.connect(self.url, options="-c lock_timeout=10000") as connection:
            yield connection


WAITING_FOR_THE_RUN = """
    SELECT count(*) FROM pg_stat_activity
    WHERE datname = current_database() AND wait_event_type = 'Lock' AND query LIKE '%%FROM fcon.run%%FOR UPDATE%%'
"""


def wait_until_a_transaction_waits_for_a_run(database_url: str) -> None:
    """Returns once another connection is waiting for a run's lock; fails after 10 s."""
    deadline = time.monotonic() + 10
    with psycopg.connect(database_url, autocommit=True) as connection:
        while time.monotonic() < deadline:
            row = connection.execute(WAITING_FOR_THE_RUN).fetchone()
            if row is not None and row[0] > 0:
                return
            time.sleep(0.01)
    pytest.fail("the second ending never waited for the run's lock")


def test_two_last_tasks_ending_at_once_finish_the_run_exactly_once(
    database_url: str, tenant: Context, flow_id: UUID, force_run: ForceTask, caplog: pytest.LogCaptureFixture
):
    store = Store(_OwnConnections(database_url), FixedClock(datetime.now(UTC)), new_id)
    run_id = running_run(store, tenant, flow_id, force_run)
    task_of(store, tenant, run_id, flow_id, "read")
    task_of(store, tenant, run_id, flow_id, "read")
    first, second = claim_one(store, tenant), claim_one(store, tenant)

    def finish_second() -> None:
        with store.transaction(tenant) as tx:
            finish(tx, second)

    other = threading.Thread(target=finish_second)
    with caplog.at_level("INFO", logger="fcon.engine"):
        with store.transaction(tenant) as tx:
            finish(tx, first)
            other.start()
            wait_until_a_transaction_waits_for_a_run(database_url)
        other.join(timeout=10)

    finished = [record for record in caplog.records if record.name == "fcon.engine"]
    assert (read_run(store, tenant, run_id).state, len(finished)) == ("succeeded", 1)


# -- the overlap queue (task 6.5) ----------------------------------------------------


@dataclass(frozen=True)
class TaskState:
    state: str
    waiting_reason: str | None


TASK_STATE = "SELECT state, waiting_reason FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s"


def task_state(store: Store, tenant: Context, task_id: UUID) -> TaskState:
    with store.transaction(tenant) as tx:
        row = tx.fetch_one(TaskState, TASK_STATE, {"id": task_id})
    assert row is not None
    return row


def queued_behind(store: Store, tenant: Context, flow_id: UUID, at: datetime) -> UUID:
    """Adds a scheduled run of the flow at `at`, queued behind a run still going, and gives its plan task's id."""
    run_id = added(store, tenant, NewRun(flow_id=flow_id, started_by="schedule", scheduled_at=at))
    plan = NewTask(kind="plan", flow_id=flow_id, package_version="1.0.0", run_id=run_id, waiting_reason="predecessor")
    with store.transaction(tenant) as tx:
        task_id = add_task(tx, plan)
    assert task_id is not None
    return task_id


def test_a_run_queued_behind_another_has_its_plan_task_waiting(store: Store, tenant: Context, flow_id: UUID):
    plan = queued_behind(store, tenant, flow_id, SCHEDULED)

    assert task_state(store, tenant, plan) == TaskState("waiting", "predecessor")


def test_finishing_a_run_wakes_the_plan_task_of_the_run_queued_behind_it(
    store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask
):
    earlier = added(store, tenant, NewRun(flow_id=flow_id, started_by="backfill"))
    force_run(tenant, earlier, state="running")
    task_of(store, tenant, earlier, flow_id, "read")
    claimed = claim_one(store, tenant)
    plan = queued_behind(store, tenant, flow_id, SCHEDULED)

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert task_state(store, tenant, plan) == TaskState("queued", None)


def test_finishing_a_run_wakes_only_the_oldest_run_queued_behind_it(
    store: Store, tenant: Context, flow_id: UUID, force_run: ForceTask
):
    earlier = added(store, tenant, NewRun(flow_id=flow_id, started_by="backfill"))
    force_run(tenant, earlier, state="running")
    task_of(store, tenant, earlier, flow_id, "read")
    claimed = claim_one(store, tenant)
    next_plan = queued_behind(store, tenant, flow_id, SCHEDULED)
    later_plan = queued_behind(store, tenant, flow_id, SCHEDULED.replace(hour=7))

    with store.transaction(tenant) as tx:
        finish(tx, claimed)

    assert (task_state(store, tenant, next_plan).state, task_state(store, tenant, later_plan).state) == (
        "queued",
        "waiting",
    )
