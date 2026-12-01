"""Split pieces over time: which stored pieces of a key get a delete (#49 round 5; #31 amendment to point 14; `fcon_core`).

A route transform may split a record into pieces, each with its own `change_id`; the
cross-reference keeps the destination's id of each piece. When the key's record is sent again,
every stored piece that is no longer among the new ones gets a delete; when the key is deleted,
every stored piece does, each with its own outcome. The piece deletes bypass the route transform
and use the stored destination ids (round 6).
"""

from collections.abc import Iterable, Mapping


def piece_deletes(stored: Mapping[str, str | None], current: Iterable[str] | None) -> list[str]:
    """The `change_id`s of the stored pieces to delete, in the stored order.

    `current` holds the new pieces' `change_id`s, or None when the key itself was deleted: then
    every stored piece. A key never sent has no stored pieces, so nothing.
    """
    if current is None:
        return list(stored)
    kept = set(current)
    return [piece for piece in stored if piece not in kept]
