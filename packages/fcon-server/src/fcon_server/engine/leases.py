"""Renewing a claim's lease (engine-core design decisions 3 and 7): every 10 s by default, by the worker's supervisor (#45).

Fenced by the claim's token, by the database's clock, without an audit record (ADR 0027).
"""

from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.settings import Settings
from fcon_server.store.transaction import Transaction


def renew(tx: Transaction, claimed: ClaimedTask, settings: Settings) -> bool:
    """Moves the claim's lease to end `settings.lease` from now; gives whether a cancel was asked for.

    Raises `LeaseLostError` when the claim's token is no longer the task's.
    """
    raise NotImplementedError
