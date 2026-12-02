"""Waiting and waking (engine-core design decisions 1 and 3; #42 round 3): a task parked with its reason, then queued again.

A claimed task waits for a predecessor, a connection's hours, a budget or a parent, spending no
try and leaving no attempt row; the transaction that satisfies its condition wakes it. No audit
record (ADR 0030).
"""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fcon_server.engine import ENGINE
from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.errors import LeaseLostError
from fcon_server.store.transaction import Transaction

type WaitingReason = Literal["predecessor", "hours", "budget", "parent"]


@dataclass(frozen=True)
class _Parked:
    """The parked task's id, as the write gives it back."""

    id: UUID


# Fenced by the claim's token, as renew and the endings are. The claim count is cleared: it
# counts claims with no recorded end (#42 round 3 fix 4), and a wait is one, so a task that waits
# many times (for a budget, #46) is never failed by the sweeper's reclaim for it.
_WAIT = """
    UPDATE fcon.task
    SET state = 'waiting', waiting_reason = %(reason)s, waits_for_task_id = %(waits_for)s, claim_count = 0,
        updated_at = %(now)s, updated_by = %(engine)s, row_version = row_version + 1
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s AND state = 'claimed' AND claim_token = %(claim_token)s
    RETURNING id
"""

# Only a waiting task is woken, so a wake that comes late, or twice, changes nothing.
_WAKE = """
    UPDATE fcon.task
    SET state = 'queued', waiting_reason = NULL,
        updated_at = %(now)s, updated_by = %(engine)s, row_version = row_version + 1
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s AND state = 'waiting'
"""


def wait(tx: Transaction, claimed: ClaimedTask, reason: WaitingReason, waits_for: UUID | None = None) -> None:
    """Parks the claimed task as waiting for `reason`, and for the task `waits_for` when it names one.

    Spends no try and writes no attempt; clears the claim count, as a recorded end of the claim.
    Raises `LeaseLostError` when the claim's token is no longer the task's.
    """
    params = {
        "id": claimed.id,
        "claim_token": claimed.claim_token,
        "reason": reason,
        "waits_for": waits_for,
        "now": tx.now(),
        "engine": ENGINE,
    }
    if tx.fetch_one(_Parked, _WAIT, params) is None:
        raise LeaseLostError


def wake(tx: Transaction, task_id: UUID) -> None:
    """Queues the task `task_id` again if it is waiting; a task in any other state is left as it is."""
    tx.execute(_WAKE, {"id": task_id, "now": tx.now(), "engine": ENGINE})
