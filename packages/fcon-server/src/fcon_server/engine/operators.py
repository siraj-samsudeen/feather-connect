"""An operator's actions on a task (engine-core design decision 3; #42 round 3): cancel, and retry.

They are a person's or an agent's actions, so unlike the engine's own moves they go through the
store's helpers, with their audit record, and apply only at the row version the operator read
(convention 13). Called by the service layer behind the pages and the API.
"""

from dataclasses import dataclass
from uuid import UUID

from fcon_server.engine.errors import StateMoveError
from fcon_server.store.errors import NotFoundError
from fcon_server.store.tables import TASK
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class _Task:
    """A task's state, as an operator's action reads it."""

    state: str


_TASK = "SELECT state FROM fcon.task WHERE tenant_id = %(tenant_id)s AND id = %(id)s"


def cancel_task(tx: Transaction, task_id: UUID, row_version: int) -> None:
    """Cancels the task `task_id` if queued or waiting; flags it, for its worker to stop, if claimed.

    A claimed task's worker sees the flag at its next renewal and ends the task as cancelled
    (`finish_cancelled`). Raises `StateMoveError` for a task that has ended, `NotFoundError` for
    none, and `ChangedBySomeoneElseError` when it is no longer at `row_version`.
    """
    task = tx.fetch_one(_Task, _TASK, {"id": task_id})
    if task is None:
        raise NotFoundError
    if task.state == "claimed":
        tx.update(TASK, {"id": task_id}, {"is_cancel_requested": True}, row_version)
        return
    if task.state not in ("queued", "waiting"):
        raise StateMoveError(f"a {task.state} task cannot be cancelled")
    tx.update(TASK, {"id": task_id}, {"state": "cancelled", "waiting_reason": None}, row_version)


def retry_task(tx: Transaction, task_id: UUID, row_version: int) -> None:
    """Stub."""
    raise NotImplementedError
