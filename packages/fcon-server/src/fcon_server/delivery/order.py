"""Order: per route and slice, by commit number, ties by id, one writer at a time (design decision 3).

`lock_slices` takes the transaction lock of each route and slice, sorted, in a lock class of its
own; a seal takes them after its progress row, and `start` before it reads a slice's deliveries.
"""

from collections.abc import Iterable
from uuid import UUID

from fcon_server.store.transaction import Transaction

ORDER_LOCK_CLASS = 36  # the advisory lock class of route-and-slice locks (issue 36); sealing's is 35
_LOCK = """
    SELECT pg_advisory_xact_lock(%(lock_class)s,
        hashtext(%(tenant_id)s || ':' || %(route_id)s::text || ':' || %(partition_id)s::text))
"""


def lock_slices(tx: Transaction, slices: Iterable[tuple[UUID, UUID]]) -> None:
    """Takes the lock of each (route, slice) until the transaction ends, sorted, so two takers never deadlock.

    Two pairs whose keys share a 32-bit hash wait for each other, harmlessly.
    """
    for route_id, partition_id in sorted(set(slices)):
        tx.execute(_LOCK, {"lock_class": ORDER_LOCK_CLASS, "route_id": route_id, "partition_id": partition_id})
