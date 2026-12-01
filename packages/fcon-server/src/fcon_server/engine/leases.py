"""Renewing a claim's lease (engine-core design decisions 3 and 7): every 10 s by default, by the worker's supervisor (#45).

Fenced by the claim's token, by the database's clock, without an audit record (ADR 0027).
"""

from dataclasses import dataclass

from fcon_server.engine import ENGINE
from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.errors import LeaseLostError
from fcon_server.engine.settings import Settings
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class _Renewed:
    """The renewed task's cancel flag, as the renewal gives it back."""

    is_cancel_requested: bool


_RENEW = """
    UPDATE fcon.task
    SET lease_ends_at = statement_timestamp() + %(lease)s,
        updated_at = %(now)s, updated_by = %(engine)s, row_version = row_version + 1
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s AND state = 'claimed' AND claim_token = %(claim_token)s
    RETURNING is_cancel_requested
"""


def renew(tx: Transaction, claimed: ClaimedTask, settings: Settings) -> bool:
    """Moves the claim's lease to end `settings.lease` from now; gives whether a cancel was asked for.

    A cancel asked for is the supervisor's cue to end the task as cancelled at its next block
    boundary (#42 round 3).

    Raises `LeaseLostError` when the claim's token is no longer the task's.
    """
    params = {
        "id": claimed.id,
        "claim_token": claimed.claim_token,
        "lease": settings.lease,
        "now": tx.now(),
        "engine": ENGINE,
    }
    renewed = tx.fetch_one(_Renewed, _RENEW, params)
    if renewed is None:
        raise LeaseLostError
    return renewed.is_cancel_requested
