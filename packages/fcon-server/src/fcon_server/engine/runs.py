"""Adding runs (engine-core design decision 4): each way of starting keeps a run once by its own key.

A scheduled run is keyed by its flow and time, a day's run by its flow and day, a readiness
firing and a run by hand by a key of their own; a backfill has none. Called by the scheduler
(#44) and by a person starting a run.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fcon_server.engine import ENGINE
from fcon_server.store.tables import RUN
from fcon_server.store.transaction import Transaction

logger = logging.getLogger("fcon.engine")

# Locked before any of the run's plan, read or seal tasks ends, so two last tasks ending at once
# serialize on it and exactly one finishes the run (design decision 5).
_LOCK = "SELECT id FROM fcon.run WHERE tenant_id = %(tenant_id)s AND id = %(id)s FOR UPDATE"

# A running run (not a day's run, which waits for its close) whose plan, read and seal tasks have
# all ended: failed if one failed, succeeded if all are done. Deliver tasks don't hold it open
# (#42 round 1 fix 3); a failed run is final, as only a running one is changed.
_FINISH = """
    WITH ended AS (
        SELECT count(*) FILTER (WHERE state NOT IN ('done', 'failed', 'cancelled')) AS open,
            count(*) FILTER (WHERE state = 'failed') AS failed,
            count(*) FILTER (WHERE state <> 'done') AS not_done
        FROM fcon.task
        WHERE tenant_id = %(tenant_id)s AND run_id = %(id)s AND kind IN ('plan', 'read', 'seal')
    )
    UPDATE fcon.run AS run
    SET state = CASE WHEN ended.failed > 0 THEN 'failed' ELSE 'succeeded' END,
        updated_at = %(now)s, updated_by = %(engine)s, row_version = run.row_version + 1
    FROM ended
    WHERE run.tenant_id = %(tenant_id)s AND run.id = %(id)s AND run.state = 'running' AND run.started_by <> 'day'
        AND ended.open = 0 AND (ended.failed > 0 OR ended.not_done = 0)
    RETURNING run.tenant_id, run.id, run.flow_id, run.state
"""

# The plan task, waiting for its predecessor, of the oldest run of the flow queued behind the one
# that finished (#42 round 3, the overlap queue).
_WAKE_NEXT_RUN = """
    UPDATE fcon.task AS task
    SET state = 'queued', waiting_reason = NULL,
        updated_at = %(now)s, updated_by = %(engine)s, row_version = task.row_version + 1
    WHERE task.tenant_id = %(tenant_id)s AND task.id = (
        SELECT plan.id
        FROM fcon.task AS plan
        JOIN fcon.run AS run ON run.tenant_id = plan.tenant_id AND run.id = plan.run_id
        WHERE plan.tenant_id = %(tenant_id)s AND run.tenant_id = %(tenant_id)s AND run.flow_id = %(flow_id)s
            AND run.state = 'queued' AND plan.kind = 'plan' AND plan.state = 'waiting'
            AND plan.waiting_reason = 'predecessor'
        ORDER BY run.created_at, run.id
        LIMIT 1
    )
"""

_START = """
    UPDATE fcon.run SET state = 'running', updated_at = %(now)s, updated_by = %(engine)s, row_version = row_version + 1
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s AND state = 'queued'
"""

type StartedBy = Literal["schedule", "hand", "readiness", "backfill", "day"]


@dataclass(frozen=True)
class NewRun:
    """A run to add: its flow, how it started, and the key columns that way of starting takes.

    A scheduled run takes `scheduled_at`; a day's run `day` and the flow's `time_zone`; a
    readiness firing or a run by hand its `start_key`; a backfill none. A start the scheduler
    skips (overlap, a pause, a flow switched off, catch-up) is recorded with its `skip_reason`.
    """

    flow_id: UUID
    started_by: StartedBy
    scheduled_at: datetime | None = None
    start_key: str | None = None
    day: date | None = None
    time_zone: str | None = None
    skip_reason: str | None = None


def add_run(tx: Transaction, run: NewRun) -> UUID | None:
    """Adds `run`; gives its id, or None when its start has a run already.

    A run is added queued; a skipped one skipped, with no tasks; a day's run running, since it
    has no plan to start it (#42 round 3).

    A run by hand is a person's or an agent's action, with its audit record; every other start
    is the engine's own work, without one (ADR 0030).
    """
    values = {
        "flow_id": run.flow_id,
        "started_by": run.started_by,
        "state": _first_state(run),
        "skip_reason": run.skip_reason,
        "scheduled_at": run.scheduled_at,
        "start_key": run.start_key,
        "day": run.day,
        "time_zone": run.time_zone,
    }
    key = tx.insert_if_absent(RUN, values) if run.started_by == "hand" else tx.insert_engine_work(RUN, values)
    return None if key is None else UUID(str(key["id"]))


@dataclass(frozen=True)
class _Finished:
    """A run as its finishing gives it back, for the log line."""

    tenant_id: str
    id: UUID
    flow_id: UUID
    state: str


def run_held_open(kind: str, run_id: UUID | None) -> UUID | None:
    """The run a task of `kind` holds open, or None: a plan, read or seal task holds its run; a deliver task none."""
    return None if kind == "deliver" else run_id


def lock_run(tx: Transaction, run_id: UUID) -> None:
    """Locks the run `run_id`'s row, before any of its tasks is changed (design decision 5: the run before the task)."""
    tx.execute(_LOCK, {"id": run_id})


def finish_run(tx: Transaction, run_id: UUID) -> None:
    """Finishes the run `run_id` if its plan, read and seal tasks have all ended, and logs it.

    Called, with the run locked by `lock_run`, in the transaction that ends one of those tasks.
    A run that finishes wakes the next run of its flow queued behind it.
    """
    finished = tx.fetch_one(_Finished, _FINISH, {"id": run_id, "now": tx.now(), "engine": ENGINE})
    if finished is None:
        return
    logger.info("tenant %s: run %s of flow %s %s", finished.tenant_id, finished.id, finished.flow_id, finished.state)
    tx.execute(_WAKE_NEXT_RUN, {"flow_id": finished.flow_id, "now": tx.now(), "engine": ENGINE})


def _first_state(run: NewRun) -> str:
    """The state `run` is added in."""
    if run.skip_reason is not None:
        return "skipped"
    return "running" if run.started_by == "day" else "queued"


def start_run(tx: Transaction, run_id: UUID) -> None:
    """Moves the run `run_id` from queued to running, at its first plan claim; a run in any other state is left as it is.

    The supervisor (#45) calls it after claiming a plan task, in a transaction of the claimed
    task's tenant (design decision 2), so the run's row is locked here on its own, never after
    the task's (design decision 5). The engine's own move: no audit record (ADR 0030).
    """
    tx.execute(_START, {"id": run_id, "now": tx.now(), "engine": ENGINE})


def cancel_run(tx: Transaction, run_id: UUID, row_version: int, *, by_overlap: bool = False) -> None:
    """Stub."""
    raise NotImplementedError
