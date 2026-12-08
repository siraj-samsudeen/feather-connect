"""A route's record transforms: the pieces a route sends for one source change (#49 rounds 3 to 6; `fcon_core`).

A route transform, `fn(change, ctx)`, returns a change, a list of changes (pieces), or `Skip`.
The route's transforms run in order, each on every piece the one before made; the pieces are
then numbered, so each has the `change_id` of its source key and index and its own
idempotency key. A delete cannot be split. The in-memory engine and the package host both call
`route_pieces` (design decisions 1 and 2), so the two cannot drift. Never sends anything itself.
"""

from collections.abc import Sequence
from dataclasses import replace

from fcon_sdk.changes import Change
from fcon_sdk.connectors import Context
from fcon_sdk.core.keys import change_id, idem_key
from fcon_sdk.declarations import Transform
from fcon_sdk.values import Skip


def _pieces_of(result: object, change: Change) -> list[Change]:
    """What one transform made of `change`, as a list of pieces; raises `TypeError` for a split delete or a wrong value."""
    if result is Skip:
        return []
    if isinstance(result, Change):
        return [result]
    if isinstance(result, list) and all(isinstance(each, Change) for each in result):  # pyright: ignore[reportUnknownVariableType]
        if change.op == "delete":
            raise TypeError(f"{change.key}: a route transform returned a list for a delete, which cannot be split")
        return list(result)  # pyright: ignore[reportUnknownArgumentType]
    raise TypeError(f"{change.key}: a route transform returned {result!r}, not a change, a list of changes or Skip")


def route_pieces(change: Change, transforms: Sequence[Transform], ctx: Context, block: str) -> list[Change]:
    """The pieces the route sends for one source change of the block whose idempotency key is `block`.

    Each transform runs on every piece the one before made; piece n gets the `change_id` of the
    source key and n, and its idempotency key from `block`. Raises `TypeError`, a programming
    error that fails the delivery, when a transform splits a delete or returns something else.
    """
    pieces = [change]
    for transform in transforms:
        pieces = [made for piece in pieces for made in _pieces_of(transform(piece, ctx), piece)]
    numbered = [change_id(change.key, n) for n in range(len(pieces))]
    return [
        replace(piece, change_id=at, idem_key=idem_key(block, at)) for piece, at in zip(pieces, numbered, strict=True)
    ]
