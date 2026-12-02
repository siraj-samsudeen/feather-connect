"""Adding tasks (engine-core design decision 4): one table for the four kinds, each kept once by its unique index.

A task is added queued, its "not before" the database's clock (ADR 0029). Called by the
scheduler (#44), by a plan or a seal task's effect, and by the ledger (#36).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from fcon_server.engine.waits import WaitingReason
from fcon_server.store.errors import StoreError
from fcon_server.store.tables import TASK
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
    waiting_reason: WaitingReason | None = None


@dataclass(frozen=True)
class _TaskId:
    """A task's id, as a query gives it."""

    id: UUID


_OPEN_SEAL_TASK = """
    SELECT id FROM fcon.task
    WHERE tenant_id = %(tenant_id)s AND kind = 'seal' AND partition_id = %(partition_id)s
        AND state IN ('queued', 'waiting')
"""


def add_task(tx: Transaction, task: NewTask) -> UUID | None:
    """Adds `task`, queued, or waiting when it has a waiting reason; gives its id, or None when a unique rule finds one like it.

    A run queued behind another (overlap) has its plan task added waiting for its predecessor,
    and woken when the earlier run finishes.

    Its "not before" is left to the column's default, the database's clock (ADR 0029). The
    engine's own work: no audit record (ADR 0030).
    """
    values = {
        "kind": task.kind,
        "state": "queued" if task.waiting_reason is None else "waiting",
        "waiting_reason": task.waiting_reason,
        "flow_id": task.flow_id,
        "package_version": task.package_version,
        "run_id": task.run_id,
        "partition_id": task.partition_id,
        "delivery_id": task.delivery_id,
        "interval_at": task.interval_at,
        "priority": task.priority,
    }
    key = tx.insert_engine_work(TASK, values)
    return None if key is None else UUID(str(key["id"]))


def add_seal_task(tx: Transaction, task: NewTask) -> UUID:
    """Adds the seal task `task` unless its partition has one queued or waiting; gives the id of the open one."""
    added = add_task(tx, task)
    if added is not None:
        return added
    open_task = tx.fetch_one(_TaskId, _OPEN_SEAL_TASK, {"partition_id": task.partition_id})
    if open_task is None:  # pragma: no cover - the open one ended between the insert and this read
        raise StoreError("the partition's open seal task ended while another was asked for; ask again")
    return open_task.id
