"""Ending an attempt (engine-core design decisions 1 and 3): the claim's last write, fenced by its token.

Called by a worker's supervisor (#45) in the transaction that writes the task's effect, so the
effect and the end commit together, or roll back together when the lease was lost. No audit
record (ADR 0027).
"""

from dataclasses import dataclass
from uuid import UUID

from fcon_server.engine import ENGINE
from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.errors import LeaseLostError
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class _Ended:
    """The ended task's id, as the write gives it back."""

    id: UUID


_FINISH = """
    UPDATE fcon.task
    SET state = 'done', updated_at = %(now)s, updated_by = %(engine)s, row_version = row_version + 1
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s AND state = 'claimed' AND claim_token = %(claim_token)s
    RETURNING id
"""


def finish(tx: Transaction, claimed: ClaimedTask) -> None:
    """Marks the claimed task done; raises `LeaseLostError` when the claim's token is no longer the task's.

    The raise rolls back the caller's transaction, and with it the effect written there.
    """
    params = {"id": claimed.id, "claim_token": claimed.claim_token, "now": tx.now(), "engine": ENGINE}
    if tx.fetch_one(_Ended, _FINISH, params) is None:
        raise LeaseLostError
