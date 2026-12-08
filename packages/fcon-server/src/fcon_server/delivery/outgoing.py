"""A block as a destination gets it, and its answers as the ledger records them: what every sender shares.

The deliver task on a worker and `fcon data deliver` both send a delivery's blocks. `change_block`
makes the SDK's `ChangeBlock` of a block's changes: its key, its slice, its kind, and each change
with its idempotency key and the destination's ids of the key's pieces the route holds.
`answer` turns the destination's outcome for a change into the ledger's `Answer`.
"""

from dataclasses import dataclass
from datetime import datetime

from fcon_sdk.changes import BlockKind, Change, ChangeBlock, Outcomes
from fcon_sdk.core.keys import block_key, idem_key
from fcon_sdk.values import Partition
from fcon_server.delivery import sending
from fcon_server.delivery.ledger import Delivery
from fcon_server.delivery.recording import Answer
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class _Partition:
    """A slice's values and bounds."""

    values: dict[str, object]
    starts_at: datetime | None
    ends_at: datetime | None


_PARTITION = """
    SELECT "values", starts_at, ends_at FROM fcon.partition WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


def block_kind(delivery: Delivery) -> BlockKind:
    """What the destination is told the block is: a route's starting state, a slice's whole state, or changes."""
    if delivery.kind == "starting":
        return "starting"
    return "complete" if delivery.content == "state" else "changes"


def _partition_of(tx: Transaction, delivery: Delivery) -> Partition:
    """The delivery's slice, as a destination gets it."""
    found = tx.fetch_one(_Partition, _PARTITION, {"id": delivery.partition_id})
    if found is None:  # pragma: no cover - a delivery's slice is kept while the delivery is
        raise LookupError(delivery.partition_id)
    return Partition(found.values, found.starts_at, found.ends_at)  # type: ignore[arg-type]


def change_block(
    tx: Transaction, delivery: Delivery, number: int, maybe_sent: bool, changes: list[sending.Change]
) -> ChangeBlock:
    """The block as the destination gets it: its key, its slice, and each change with its keys and known ids."""
    key = block_key(str(delivery.id), number)
    known = {each: sending.stored_pieces(tx, delivery.route_id, each) for each in {change.key for change in changes}}
    sent = tuple(
        Change(
            change.change_id,
            change.op,
            change.key,
            None if change.op == "delete" else change.fields,
            idem_key(key, change.change_id),
            known[change.key],
            maybe_sent,
        )
        for change in changes
    )
    return ChangeBlock(str(delivery.id), number, _partition_of(tx, delivery), block_kind(delivery), key, sent)


def answer(change: sending.Change, outcomes: Outcomes) -> Answer:
    """The answer to the change, as the destination gave it."""
    outcome = outcomes[change.change_id]
    return Answer.to(change, outcome.status, dest_id=outcome.dest_id, reason=outcome.reason)
