"""Ending an attempt (engine-core design decisions 1 and 3): the claim's last write, fenced by its token.

Called by a worker's supervisor (#45) in the transaction that writes the task's effect, so the
effect and the end commit together, or roll back together when the lease was lost.
"""

from fcon_server.engine.claims import ClaimedTask
from fcon_server.store.transaction import Transaction


def finish(tx: Transaction, claimed: ClaimedTask) -> None:
    """Marks the claimed task done; raises `LeaseLostError` when the claim's token is no longer the task's."""
    raise NotImplementedError
