"""What a sender asks the ledger while it sends a delivery (design decisions 1 and 4; adversarial review 1 to 3).

Every service takes the caller's transaction and the attempt `start` gave, and first checks the
attempt is still the delivery's running one with a live lease on the database's clock; else
`LeaseLostError`, and the sender stops. `renew` moves the lease on; `mark_block_started` records
the block being sent, committed before the destination is called, so a later attempt knows it is
maybe sent (`fcon_sdk.core.sending`). `blocks_to_send` gives the blocks no `delivery_block` row
marks done. `block_changes` gives a block's changes:

- `changes`: the version's records blocks, one to one, without the rows sealing left out; a
  deleted record is a delete of its key.
- `state`: the slice's present records as of the delivery's commit (the snapshot, pinned since
  the delivery was made), in key order, in blocks of the size fixed at the first attempt.
- `records`: the records released into the delivery, each read from its version's block and row.

A key the route already holds at a higher commit (its cross-reference's `applied_commit`) is
left out and counted replaced, so a late delivery never overwrites newer data.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal
from uuid import UUID

from fcon_sdk.core.keys import change_id, record_key
from fcon_sdk.core.sending import is_maybe_sent
from fcon_server.data.blocks import BlockRecord, decode_records
from fcon_server.data.snapshot import content_as_of
from fcon_server.delivery import ledger
from fcon_server.delivery.ledger import Delivery
from fcon_server.delivery.order import LEASE, Started
from fcon_server.delivery.routes import dataset_of
from fcon_server.store.transaction import Transaction

type Operation = Literal["upsert", "delete"]


class LeaseLostError(Exception):
    """The attempt is no longer the delivery's running one with a live lease: its sender stops."""

    def __init__(self, attempt: Started) -> None:
        super().__init__(f"attempt {attempt.attempt} of delivery {attempt.delivery_id} no longer holds its lease")


@dataclass(frozen=True)
class RunningAttempt:
    """The attempt's row, checked running with a live lease, locked until the transaction ends."""

    id: UUID
    row_version: int


_RUNNING = """
    SELECT id, row_version FROM fcon.delivery_attempt
    WHERE tenant_id = %(tenant_id)s AND delivery_id = %(delivery_id)s AND number = %(number)s
        AND state = 'running' AND lease_ends_at > statement_timestamp()
    FOR UPDATE
"""


def check_running(tx: Transaction, attempt: Started) -> RunningAttempt:
    """The attempt, still running with a live lease; raises `LeaseLostError` when it is not."""
    found = tx.fetch_one(RunningAttempt, _RUNNING, {"delivery_id": attempt.delivery_id, "number": attempt.attempt})
    if found is None:
        raise LeaseLostError(attempt)
    return found


def running_delivery(tx: Transaction, attempt: Started) -> Delivery:
    """The attempt's delivery, locked, once the attempt is checked; `LookupError` when the tenant has none."""
    delivery = ledger.read(tx, attempt.delivery_id, held=True)
    check_running(tx, attempt)
    return delivery


# Only the lease's end and the block being sent move, as the engine's renewal moves a claim's lease:
# progress, not an edit a person makes, so no new row version and no audit record.
_RENEW = """
    UPDATE fcon.delivery_attempt SET lease_ends_at = statement_timestamp() + %(lease)s
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""
_BLOCK_STARTED = """
    UPDATE fcon.delivery_attempt SET block_started = %(block)s, lease_ends_at = statement_timestamp() + %(lease)s
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


def renew(tx: Transaction, attempt: Started, lease: timedelta = LEASE) -> None:
    """Moves the attempt's lease to end `lease` from the database's now."""
    running_delivery(tx, attempt)
    found = check_running(tx, attempt)
    tx.execute(_RENEW, {"id": found.id, "lease": lease})


def mark_block_started(tx: Transaction, attempt: Started, block: int, lease: timedelta = LEASE) -> None:
    """Records that the attempt starts sending `block`, and renews its lease; commit it before sending."""
    running_delivery(tx, attempt)
    found = check_running(tx, attempt)
    tx.execute(_BLOCK_STARTED, {"id": found.id, "block": block, "lease": lease})


@dataclass(frozen=True)
class BlockToSend:
    """A block not done yet, and whether an earlier attempt may have sent it."""

    number: int
    maybe_sent: bool


@dataclass(frozen=True)
class Change:
    """One change to send: its `change_id` and key, upsert or delete, its fields, and where it is stored.

    `block_number` and `row_index` point to the record: its version's block and row for a
    version's changes or released records, the delivery's block and row for a slice's state.
    """

    change_id: str
    key: str
    op: Operation
    fields: dict[str, Any]
    block_number: int
    row_index: int


@dataclass(frozen=True)
class BlockOfChanges:
    """A block's changes to send, and how many were left out because the route holds them newer."""

    number: int
    changes: list[Change]
    replaced: int


@dataclass(frozen=True)
class _Number:
    """A number a query gives."""

    number: int


_DONE = "SELECT number FROM fcon.delivery_block WHERE tenant_id = %(tenant_id)s AND delivery_id = %(delivery_id)s"
_STARTED_BEFORE = """
    SELECT block_started AS number FROM fcon.delivery_attempt
    WHERE tenant_id = %(tenant_id)s AND delivery_id = %(delivery_id)s AND number < %(number)s
        AND block_started IS NOT NULL
"""


def blocks_to_send(tx: Transaction, attempt: Started) -> list[BlockToSend]:
    """The delivery's blocks no `delivery_block` row marks done, in order, each maybe sent or not."""
    delivery = running_delivery(tx, attempt)
    params = {"delivery_id": delivery.id, "number": attempt.attempt}
    done = {row.number for row in tx.fetch_all(_Number, _DONE, params)}
    started = {row.number for row in tx.fetch_all(_Number, _STARTED_BEFORE, params)}
    return [
        BlockToSend(number, is_maybe_sent(number in started, previous_outcomes_complete=False))
        for number in range(_block_count(tx, delivery, attempt.block_size))
        if number not in done
    ]


def block_changes(tx: Transaction, attempt: Started, block: int) -> BlockOfChanges:
    """The changes of the delivery's block `block`, without those the route holds newer."""
    delivery = running_delivery(tx, attempt)
    if delivery.content == "changes":
        changes = _version_changes(tx, delivery, block)
    elif delivery.content == "state":
        changes = _state_changes(tx, delivery, block, attempt.block_size)
    else:
        changes = _released_changes(tx, delivery, block, attempt.block_size)
    newer = _held_newer(tx, delivery, [change.change_id for change in changes])
    kept = [change for change in changes if change.change_id not in newer]
    return BlockOfChanges(block, kept, len(changes) - len(kept))


def _block_count(tx: Transaction, delivery: Delivery, size: int) -> int:
    """How many blocks the delivery sends."""
    if delivery.content == "changes":
        return len(_records_blocks(tx, delivery))
    rows = len(_state(tx, delivery)) if delivery.content == "state" else len(_released(tx, delivery))
    return -(-rows // size)


@dataclass(frozen=True)
class _RecordsBlock:
    """One records block of a version: its number in the read, its left-out rows and its bytes."""

    number: int
    left_out_rows: list[int]
    data: bytes


_RECORDS_BLOCKS = """
    SELECT number, left_out_rows, data FROM fcon.record_block
    WHERE tenant_id = %(tenant_id)s AND version_id = %(version_id)s AND kind = 'records' ORDER BY number
"""


def _records_blocks(tx: Transaction, delivery: Delivery) -> list[_RecordsBlock]:
    """The records blocks of the delivery's version, in the order the read wrote them."""
    return tx.fetch_all(_RecordsBlock, _RECORDS_BLOCKS, {"version_id": delivery.version_id})


def _change(key: str, record: BlockRecord, key_field: str, where: tuple[int, int]) -> Change:
    """The change a stored record makes: a delete of its key, or an upsert of its fields."""
    if record.is_deleted:
        return Change(change_id(key), key, "delete", {key_field: key}, *where)
    return Change(change_id(key), key, "upsert", dict(record.fields), *where)


def _version_changes(tx: Transaction, delivery: Delivery, block: int) -> list[Change]:
    """The changes of the version's records block sent as the delivery's block `block`."""
    stored = _records_blocks(tx, delivery)[block]
    key_field = dataset_of(tx, delivery.dataset_id).key_field
    left_out = set(stored.left_out_rows)
    return [
        _change(record_key(record.fields, key_field), record, key_field, (stored.number, row))
        for row, record in enumerate(decode_records(stored.data))
        if row not in left_out
    ]


def _state(tx: Transaction, delivery: Delivery) -> list[tuple[str, dict[str, Any]]]:
    """The slice's present records as of the delivery's commit, in key order.

    Raises the snapshot's `SnapshotError` when the slice cannot be read so (a lost or expired version).
    """
    content = content_as_of(tx, dataset_of(tx, delivery.dataset_id), delivery.partition_id, delivery.commit_number)
    return sorted(content.items())


def _state_changes(tx: Transaction, delivery: Delivery, block: int, size: int) -> list[Change]:
    """The upserts of the slice's records in the delivery's block `block` of `size` records."""
    rows = _state(tx, delivery)[block * size : (block + 1) * size]
    return [Change(change_id(key), key, "upsert", fields, block, row) for row, (key, fields) in enumerate(rows)]


@dataclass(frozen=True)
class _Released:
    """A record released into a delivery: its key, and its version's block and row."""

    key: str
    version_id: UUID
    block_number: int
    row_index: int


_RELEASED = """
    SELECT key, version_id, block_number, row_index FROM fcon.waiting_record
    WHERE tenant_id = %(tenant_id)s AND released_delivery_id = %(delivery_id)s AND version_id IS NOT NULL
    UNION ALL
    SELECT key, version_id, block_number, row_index FROM fcon.set_aside_record
    WHERE tenant_id = %(tenant_id)s AND released_delivery_id = %(delivery_id)s AND version_id IS NOT NULL
    ORDER BY key
"""
_ONE_BLOCK = """
    SELECT number, left_out_rows, data FROM fcon.record_block
    WHERE tenant_id = %(tenant_id)s AND version_id = %(version_id)s AND number = %(number)s AND kind = 'records'
"""


def _released(tx: Transaction, delivery: Delivery) -> list[_Released]:
    """The records released into the delivery, in key order."""
    return tx.fetch_all(_Released, _RELEASED, {"delivery_id": delivery.id})


def _released_changes(tx: Transaction, delivery: Delivery, block: int, size: int) -> list[Change]:
    """The changes of the released records in the delivery's block `block` of `size` records."""
    key_field = dataset_of(tx, delivery.dataset_id).key_field
    changes: list[Change] = []
    for released in _released(tx, delivery)[block * size : (block + 1) * size]:
        params = {"version_id": released.version_id, "number": released.block_number}
        stored = tx.fetch_one(_RecordsBlock, _ONE_BLOCK, params)
        if stored is None:  # pragma: no cover - a version's blocks go only when it expires, refused before
            raise LookupError(f"the block of {released.key} is gone")
        record = decode_records(stored.data)[released.row_index]
        changes.append(_change(released.key, record, key_field, (released.block_number, released.row_index)))
    return changes


@dataclass(frozen=True)
class _ChangeId:
    """A change's id, as a query gives it."""

    change_id: str


_NEWER = """
    SELECT change_id FROM fcon.cross_reference
    WHERE tenant_id = %(tenant_id)s AND route_id = %(route_id)s AND change_id = ANY(%(change_ids)s)
        AND applied_commit > %(commit_number)s
"""


def held_newer(tx: Transaction, route_id: UUID, commit_number: int, change_ids: Sequence[str]) -> set[str]:
    """The `change_id`s the route already holds as applied at a commit above `commit_number`."""
    params = {"route_id": route_id, "change_ids": list(change_ids), "commit_number": commit_number}
    return {row.change_id for row in tx.fetch_all(_ChangeId, _NEWER, params)}


def _held_newer(tx: Transaction, delivery: Delivery, change_ids: Sequence[str]) -> set[str]:
    """`held_newer` for the delivery's route and commit."""
    return held_newer(tx, delivery.route_id, delivery.commit_number, change_ids)


@dataclass(frozen=True)
class _Piece:
    """A piece of a key sent on a route, and the destination's id of it."""

    change_id: str
    destination_id: str | None


_PIECES = """
    SELECT change_id, destination_id FROM fcon.cross_reference
    WHERE tenant_id = %(tenant_id)s AND route_id = %(route_id)s AND key = %(key)s ORDER BY change_id
"""


def stored_pieces(tx: Transaction, route_id: UUID, key: str) -> dict[str, str | None]:
    """The pieces of the key the route holds, each `change_id` with its destination id (`fcon_sdk.core.pieces`)."""
    return {
        piece.change_id: piece.destination_id
        for piece in tx.fetch_all(_Piece, _PIECES, {"route_id": route_id, "key": key})
    }
