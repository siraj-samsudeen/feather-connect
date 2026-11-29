"""Order: which copy of a record counts, and when a version may go to a route (#31 point 7, R3.7, R3.22; `fcon_core`).

Within one read the last copy of a key counts. On a route, a partition's versions go strictly in
order: one waits until every earlier one is done for ordering (applied, skipped, superseded,
reversed or lost, #31 round 3's state machine); other partitions and routes go on.
"""

from collections.abc import Iterable, Mapping, Sequence

from fcon_sdk.core.keys import record_key

DONE_FOR_ORDERING = frozenset({"applied", "skipped", "superseded", "reversed", "lost"})


def last_copies(records: Sequence[Mapping[str, object]], key_field: str) -> list[Mapping[str, object]]:
    """Each key's last copy, in the order the last copies were read.

    Raises `ValueError` for a record without its key.
    """
    last = {record_key(record, key_field): index for index, record in enumerate(records)}
    return [records[index] for index in sorted(last.values())]


def may_start(earlier: Iterable[str]) -> bool:
    """Whether a version's delivery may start, given the states of the partition's earlier deliveries on that route."""
    return all(state in DONE_FOR_ORDERING for state in earlier)
