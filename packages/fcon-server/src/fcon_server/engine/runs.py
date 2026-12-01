"""Adding runs (engine-core design decision 4): each way of starting keeps a run once by its own key.

A scheduled run is keyed by its flow and time, a day's run by its flow and day, a readiness
firing and a run by hand by a key of their own; a backfill has none. Called by the scheduler
(#44) and by a person starting a run.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fcon_server.store.tables import RUN
from fcon_server.store.transaction import Transaction

type StartedBy = Literal["schedule", "hand", "readiness", "backfill", "day"]


@dataclass(frozen=True)
class NewRun:
    """A run to add: its flow, how it started, and the key columns that way of starting takes.

    A scheduled run takes `scheduled_at`; a day's run `day` and the flow's `time_zone`; a
    readiness firing or a run by hand its `start_key`; a backfill none.
    """

    flow_id: UUID
    started_by: StartedBy
    scheduled_at: datetime | None = None
    start_key: str | None = None
    day: date | None = None
    time_zone: str | None = None


def add_run(tx: Transaction, run: NewRun) -> UUID | None:
    """Adds `run`, queued; gives its id, or None when its start has a run already.

    A run by hand is a person's or an agent's action, with its audit record; every other start
    is the engine's own work, without one (ADR 0030).
    """
    values = {
        "flow_id": run.flow_id,
        "started_by": run.started_by,
        "state": "queued",
        "scheduled_at": run.scheduled_at,
        "start_key": run.start_key,
        "day": run.day,
        "time_zone": run.time_zone,
    }
    key = tx.insert_if_absent(RUN, values) if run.started_by == "hand" else tx.insert_engine_work(RUN, values)
    return None if key is None else UUID(str(key["id"]))
