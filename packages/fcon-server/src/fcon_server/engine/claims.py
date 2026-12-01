"""Claiming a task (engine-core design decisions 2, 6 and 7): one statement, across tenants, fair between flows.

A worker's supervisor (#45) claims; the claim gives the task with its tenant, and every later
statement for it runs in a context built from that tenant.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fcon_server.engine.settings import Settings
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class ClaimedTask:
    """A task as its claim gives it: whose it is, what to do, and the token that fences each write of this claim."""

    tenant_id: str
    id: UUID
    kind: str
    run_id: UUID | None
    flow_id: UUID
    package_version: str
    partition_id: UUID | None
    delivery_id: UUID | None
    interval_at: datetime | None
    claim_token: UUID
    claim_count: int
    lease_ends_at: datetime


def claim(tx: Transaction, settings: Settings) -> ClaimedTask | None:
    """Claims the next task any tenant has to do, or gives None when there is none."""
    raise NotImplementedError
