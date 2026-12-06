"""A state delivery's slice: its present records as of the delivery's commit, in key order, read once per attempt.

The snapshot (`fcon_server.data.snapshot`) gives the slice as of a commit, which the delivery's
own pin keeps readable; the key order and the content are then fixed, so every attempt sends the
same blocks (adversarial review, round 2 point 8).
"""

from typing import Any

from fcon_server.data.snapshot import content_as_of
from fcon_server.delivery.ledger import Delivery
from fcon_server.delivery.routes import dataset_of
from fcon_server.store.transaction import Transaction

type Rows = list[tuple[str, dict[str, Any]]]


def state_of(tx: Transaction, delivery: Delivery, cache: dict[str, Any]) -> Rows:
    """The slice's present records as of the delivery's commit, in key order; read once into `cache`.

    Raises the snapshot's `SnapshotError` when the slice cannot be read so (a lost or expired version).
    """
    if "state" not in cache:
        dataset = dataset_of(tx, delivery.dataset_id)
        cache["state"] = sorted(content_as_of(tx, dataset, delivery.partition_id, delivery.commit_number).items())
    rows: Rows = cache["state"]
    return rows
