"""A delivery's row and its moves: round 3's state machine of issue 31, and nothing else (design decision 5).

`move` checks every move against the table and writes it through `tx.update` at the row version
read, so a racing move gets "changed by someone else" (convention 13). Retry, skip, supersede,
hold, approve, reverse and loss are each one move of this table; the services that decide them
live beside it.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fcon_server.store.tables import DELIVERY
from fcon_server.store.transaction import Transaction

type DeliveryKind = Literal["live", "starting", "catch_up", "moved_out", "replay", "released"]
type Content = Literal["changes", "state", "records"]
type DeliveryState = Literal[
    "waiting", "applying", "applied", "failed", "held", "skipped", "superseded", "reversing", "reversed", "lost"
]

# Round 3's table: any state but lost may also move to lost (its version is lost).
_MOVES: dict[str, frozenset[str]] = {
    "waiting": frozenset({"applying", "held", "skipped"}),
    "applying": frozenset({"applied", "failed"}),
    "failed": frozenset({"waiting", "held", "superseded", "skipped"}),
    "held": frozenset({"waiting", "skipped"}),
    "applied": frozenset({"reversing"}),
    "reversing": frozenset({"reversed"}),
}


@dataclass(frozen=True)
class Delivery:
    """The columns of a delivery's row the ledger's services use.

    `version_id` is None for a delivery that sends a slice's state, read as of `commit_number`;
    `block_size` is None until its first attempt fixes it.
    """

    id: UUID
    route_id: UUID
    dataset_id: UUID
    partition_id: UUID
    version_id: UUID | None
    commit_number: int
    kind: DeliveryKind
    content: Content
    state: DeliveryState
    reason: str | None
    block_size: int | None
    row_version: int


class StateMoveError(Exception):
    """A delivery asked to move between two states round 3's table does not join."""


def can_move(from_state: DeliveryState, to: DeliveryState) -> bool:
    """Whether round 3's table joins the two states."""
    return to in _MOVES.get(from_state, frozenset()) or (to == "lost" and from_state != "lost")


DELIVERY_COLUMNS = """
    id, route_id, dataset_id, partition_id, version_id, commit_number, kind, content, state, reason, block_size,
    row_version
"""
_READ = "SELECT" + DELIVERY_COLUMNS + "FROM fcon.delivery WHERE tenant_id = %(tenant_id)s AND id = %(id)s"
_READ_HELD = _READ + " FOR UPDATE"


def read(tx: Transaction, delivery_id: UUID, *, held: bool = False) -> Delivery:
    """The delivery `delivery_id`, its row locked until the transaction ends when `held`.

    Raises `LookupError` when the tenant has no such delivery.
    """
    found = tx.fetch_one(Delivery, _READ_HELD if held else _READ, {"id": delivery_id})
    if found is None:
        raise LookupError(f"no delivery {delivery_id}")
    return found


def move(tx: Transaction, delivery: Delivery, to: DeliveryState, values: Mapping[str, object] | None = None) -> int:
    """Moves the delivery to `to` with `values`, at the row version read, and gives the row's new version.

    Raises `StateMoveError` for a move round 3's table does not allow, and the store's
    `ChangedBySomeoneElseError` when the row moved since it was read.
    """
    if not can_move(delivery.state, to):
        raise StateMoveError(f"a delivery cannot move from {delivery.state} to {to}")
    return tx.update(DELIVERY, {"id": delivery.id}, {"state": to, **(values or {})}, delivery.row_version)
