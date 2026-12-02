"""Adding runs (engine-core design decision 4): each way of starting keeps a run once by its own key.

A scheduled run is keyed by its flow and time, a day's run by its flow and day, a readiness
firing and a run by hand by a key of their own; a backfill has none. Called by the scheduler
(#44) and by a person starting a run.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fcon_server.engine import ENGINE
from fcon_server.store.tables import RUN
from fcon_server.store.transaction import Transaction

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
