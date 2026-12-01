"""Adding tasks (engine-core design decision 4): one table for the four kinds, each kept once by its unique index.

A task is added queued, its "not before" the database's clock (ADR 0026). Called by the
scheduler (#44), by a plan or a seal task's effect, and by the ledger (#36).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from fcon_server.store.transaction import Transaction

type TaskKind = Literal["plan", "read", "seal", "deliver"]
type Priority = Literal["high", "normal", "low"]


@dataclass(frozen=True)
class NewTask:
    """A task to add: its kind, its flow and package version, and the references its kind takes.

    A plan takes its run only; a read its run, and a partition or a poll's `interval_at`; a seal
    its run and partition; a deliver its delivery, and its run when it has one.
    """

    kind: TaskKind
    flow_id: UUID
    package_version: str
    run_id: UUID | None = None
    partition_id: UUID | None = None
    delivery_id: UUID | None = None
    interval_at: datetime | None = None
    priority: Priority = "normal"


def add_task(tx: Transaction, task: NewTask) -> UUID | None:
    """Adds `task`, queued; gives its id, or None when a unique rule finds one like it there already."""
    raise NotImplementedError
