"""Waiting and waking (engine-core design decisions 1 and 3; #42 round 3): a task parked with its reason, then queued again.

A claimed task waits for a predecessor, a connection's hours, a budget or a parent, spending no
try and leaving no attempt row; the transaction that satisfies its condition wakes it. No audit
record (ADR 0030).
"""

from typing import Literal
from uuid import UUID

from fcon_server.engine.claims import ClaimedTask
from fcon_server.store.transaction import Transaction

type WaitingReason = Literal["predecessor", "hours", "budget", "parent"]


def wait(tx: Transaction, claimed: ClaimedTask, reason: WaitingReason, waits_for: UUID | None = None) -> None:
    """Stub."""
    raise NotImplementedError


def wake(tx: Transaction, task_id: UUID) -> None:
    """Stub."""
    raise NotImplementedError
