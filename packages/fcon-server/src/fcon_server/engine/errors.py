"""The engine's own errors: what a worker's supervisor (#45) handles by stopping the task."""

from fcon_server.store.errors import StoreError


class LeaseLostError(StoreError):
    """The claim's token is no longer the task's: its lease was lost, and another claim may hold it.

    Raised by every fenced write, so the transaction, and the effect written in it, rolls back.
    """

    def __init__(self) -> None:
        super().__init__("the task's lease was lost: stop working on it")


class StateMoveError(StoreError):
    """A run or task asked to move between two states #42 round 3's state machines do not join, such as done to queued."""
