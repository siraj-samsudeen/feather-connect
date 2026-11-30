"""Keys: a record's key, a change's identity, a block's key and each change's idempotency key (#49, `fcon_core`).

A record's key is its key field's value as text, as record state keeps it. Idempotency keys come
from the delivery, never the record (#49 round 1, fix 1): a block's key is the delivery and the
block's number, the same on every retry of that delivery; a change's key is the SHA-256 of the
block key and the change's `change_id` (round 4, fix 5), so the pieces a route transform splits a
record into keep keys of their own. Pure rules, shared by the server and the in-memory engine.
"""

import hashlib
from collections.abc import Mapping

from fcon_sdk.core.fingerprints import canonical_json


def record_key(record: Mapping[str, object], key_field: str) -> str:
    """The record's key as record state keeps it: the key field's value as text.

    Raises `ValueError` when the record has no value for the key field.
    """
    value = record.get(key_field)
    if value is None:
        raise ValueError(f"a record has no {key_field}, the dataset's key")
    return str(value)


def change_id(key: str, split_index: int = 0) -> str:
    """A change's identity: the source key and the index of the piece a route transform split it into (0 when not split)."""
    return f"{key}#{split_index}"


def key_of(change: str) -> str:
    """The source key of a `change_id`, read back by its last `#`, so a key holding `#` stays whole."""
    return change.rpartition("#")[0]


def block_key(delivery_id: str, block_no: int) -> str:
    """A block's idempotency key: its delivery and its number, the same on every retry of that delivery."""
    return f"{delivery_id}:{block_no}"


def idem_key(block: str, change: str) -> str:
    """A change's idempotency key: the SHA-256, in hex, of the block key and its `change_id`."""
    return hashlib.sha256(canonical_json([block, change]).encode()).hexdigest()
