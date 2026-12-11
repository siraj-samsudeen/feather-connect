"""A route's record transforms: the pieces a route sends for one source change (#49 rounds 3 to 6; `fcon_core`).

A route transform, `fn(change, ctx)`, returns a change, a list of changes (pieces), or `Skip`.
The route's transforms run in order, each on every piece the one before made; the pieces are
then numbered, so each has the `change_id` of its source key and index and its own
idempotency key. After an upsert, each stored piece the record no longer makes gets a delete,
which bypasses the transforms. A delete arrives with the key's last stored content: `Skip`
skips every stored piece, a change becomes one delete per stored piece, and a list fails, since
a delete cannot be split. A route's table transforms run between the record transforms and the
numbering, on the whole block (`block_pieces`, `core.table_transforms`); `shaped_block` gives a
block of the pieces and logs a transform's error; `block_pieces` logs a block's count of piece
deletes; `skipped_keys` names the source keys left with no piece, which a host answers beside
the pieces' outcomes. The in-memory engine and the package host and
`fcon data deliver` all call these (design decisions 1 to 3), so the two cannot drift. Never sends
anything itself.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from fcon_sdk.changes import Change, ChangeBlock
from fcon_sdk.connectors import Context
from fcon_sdk.core.keys import change_id, idem_key, key_of
from fcon_sdk.core.pieces import piece_deletes
from fcon_sdk.core.table_transforms import table_transformed
from fcon_sdk.declarations import Transform
from fcon_sdk.values import Skip


@dataclass(frozen=True)
class RouteShaping:
    """How a route shapes what it sends: its record transforms, its table transforms, and the dataset's key field."""

    transforms: Sequence[Transform]
    table_transforms: Sequence[Transform]
    key_field: str


def _pieces_of(result: object, change: Change) -> list[Change]:
    """What one transform made of `change`, as a list of pieces; raises `TypeError` for a split delete or a wrong value."""
    if result is Skip:
        return []
    if isinstance(result, Change):
        return [result]
    if isinstance(result, list) and all(isinstance(each, Change) for each in result):  # pyright: ignore[reportUnknownVariableType]
        if change.op == "delete":
            raise TypeError(
                f"{change.key}: a route transform returned a list for a delete, and a delete cannot be split"
            )
        return list(result)  # pyright: ignore[reportUnknownArgumentType]
    raise TypeError(f"{change.key}: a route transform returned {result!r}, not a change, a list of changes or Skip")


def transformed_pieces(change: Change, transforms: Sequence[Transform], ctx: Context) -> list[Change]:
    """The pieces the route's transforms make of `change`, each transform run on every piece the one before made, not yet numbered.

    Raises `TypeError` when a transform splits a delete or returns something else.
    """
    pieces = [change]
    for transform in transforms:
        pieces = [made for piece in pieces for made in _pieces_of(transform(piece, ctx), piece)]
    return pieces


def _piece_delete(change: Change, piece: str, block: str) -> Change:
    """A delete of one stored piece of `change`'s key, which no transform sees: it is sent with no record."""
    return replace(change, change_id=piece, op="delete", record=None, idem_key=idem_key(block, piece))


def numbered_pieces(change: Change, pieces: Sequence[Change], block: str) -> list[Change]:
    """What the route sends for `change` once its transforms made `pieces`, in the block whose idempotency key is `block`.

    `change.dest_ids` holds the key's stored pieces. An upsert's piece n gets the `change_id` of
    the source key and n, and its idempotency key from `block`; each stored piece it no longer
    makes follows as a delete. A delete the transforms kept (its first piece) becomes one delete
    per stored piece, each with the transformed record.
    """
    if change.op == "delete":
        if not pieces:  # the transform skipped the delete: no stored piece gets one
            return []
        mapped = pieces[0]
        return [
            replace(mapped, change_id=piece, idem_key=idem_key(block, piece))
            for piece in piece_deletes(change.dest_ids, None)
        ]
    numbered = [change_id(change.key, n) for n in range(len(pieces))]
    made = [
        replace(piece, change_id=at, idem_key=idem_key(block, at)) for piece, at in zip(pieces, numbered, strict=True)
    ]
    return made + [_piece_delete(change, piece, block) for piece in piece_deletes(change.dest_ids, numbered)]


def route_pieces(change: Change, transforms: Sequence[Transform], ctx: Context, block: str) -> list[Change]:
    """The pieces the route sends for one source change of the block whose idempotency key is `block`.

    Runs the route's transforms (`transformed_pieces`), then numbers what they made and adds
    the deletes (`numbered_pieces`). Raises `TypeError`, a programming error that fails the
    delivery, when a transform splits a delete or returns something else.
    """
    return numbered_pieces(change, transformed_pieces(change, transforms, ctx), block)


def block_pieces(changes: Sequence[Change], shaping: RouteShaping, ctx: Context, block: str) -> list[Change]:
    """The pieces the route sends for a block's source changes, in their order, the block's idempotency key being `block`.

    Each change goes through the record transforms, then the block's upserts through the table
    transforms at once, then each change's pieces are numbered with their deletes
    (`numbered_pieces`). Logs on `ctx.log` how many stored pieces the block's upserts no longer
    make, when any, by count only. Raises `TypeError`, a programming error that fails the
    delivery, for what either kind of transform must not return.
    """
    made = [(change, transformed_pieces(change, shaping.transforms, ctx)) for change in changes]
    made = table_transformed(made, shaping.table_transforms, ctx, shaping.key_field)
    sent: list[Change] = []
    piece_deletes_made = 0
    for change, pieces in made:
        numbered = numbered_pieces(change, pieces, block)
        if change.op == "upsert":
            piece_deletes_made += sum(1 for piece in numbered if piece.op == "delete")
        sent += numbered
    if piece_deletes_made:
        ctx.log.info("block %s: %d pieces no longer made, deleted", block, piece_deletes_made)
    return sent


def shaped_block(block: ChangeBlock, shaping: RouteShaping, ctx: Context) -> ChangeBlock:
    """`block` with the pieces the route sends (`block_pieces`) in place of its source changes.

    A transform's error is logged on `ctx.log`, whose name is the route's, by its kind only,
    never a record or a key (they can hold personal data), then raised.
    """
    try:
        pieces = block_pieces(block.changes, shaping, ctx, block.block_key)
    except Exception as err:
        ctx.log.warning("a route transform failed with %s", type(err).__name__)
        raise
    return replace(block, changes=tuple(pieces))


def skipped_keys(block: ChangeBlock, sent: ChangeBlock) -> list[str]:
    """The source keys of `block` that `sent`, the pieces its transforms made, has no piece of: the keys they skipped.

    A host lists them beside the pieces' outcomes, so the supervisor can tell a change skipped
    from one a host left unanswered.
    """
    answered = {key_of(piece.change_id) for piece in sent.changes}
    return [change.key for change in block.changes if change.key not in answered]
