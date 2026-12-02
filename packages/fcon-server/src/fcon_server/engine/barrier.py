"""Stub."""

from dataclasses import dataclass
from uuid import UUID

from fcon_server.engine.claims import ClaimedTask
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class SealReads:
    """Stub."""

    done: tuple[UUID, ...]
    is_any_failed: bool


def reads_to_seal(tx: Transaction, claimed: ClaimedTask) -> SealReads:
    """Stub."""
    return SealReads((), is_any_failed=False)
