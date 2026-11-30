"""The connector kit: checks a connector's own tests call to prove it is safe after a crash (#49 rounds 1, 2 and 6).

- `check_resend_after_crash`: the destination writes part of a block, the process "dies" before
  its outcomes are kept, and the hub sends the whole block again, its changes marked maybe sent;
  no record may be at the destination twice, and none missing.
- `check_resend_after_retry`: the same, where the destination wrote part and asked to try again.
- `check_source_resumes`: the source is read once, then resumed from every read cursor it gave;
  no record after that cursor may be lost.

The resend follows the hub's own rules (`fcon_sdk.core`): the same block and idempotency keys,
`find()` first for a "search_first" destination, by `change_id`. A failed check raises
`KitFailure` saying which key and why. `read_back` gives the key of every copy of a record at the
destination (its value or its text), one entry per copy, so a check can count them.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace

from fcon_sdk.changes import Change, ChangeBlock, Outcomes, Record
from fcon_sdk.connectors import Context, Destination, Source
from fcon_sdk.core.keys import block_key, change_id, idem_key, record_key
from fcon_sdk.core.sending import find_before_write, outcomes_or_retry
from fcon_sdk.engine.clock import ControlledClock
from fcon_sdk.engine.context import context_for
from fcon_sdk.values import Partition

KIT_DELIVERY = "connector-kit"  # the delivery id of the kit's block


class KitFailure(AssertionError):
    """A connector failed one of the kit's checks; the message names the key and what happened."""


def _context(connector: Source | Destination, ctx: Context | None) -> Context:
    """The context a check gives the connector: the caller's, else one with its settings' code defaults."""
    return ctx if ctx is not None else context_for(connector, "connector-kit", ControlledClock(), {}, {})


def _block(records: Sequence[Record], key: str) -> ChangeBlock:
    """The kit's block of upserts of the records, with the keys the hub gives them."""
    key_of_block = block_key(KIT_DELIVERY, 0)
    changes: list[Change] = []
    for record in records:
        piece = change_id(record_key(record, key))
        changes.append(Change(piece, "upsert", record_key(record, key), record, idem_key(key_of_block, piece)))
    return ChangeBlock(KIT_DELIVERY, 0, Partition({}), "changes", key_of_block, tuple(changes))


def _resend(
    destination: Destination, context: Context, whole: ChangeBlock, read_back: Callable[[], Iterable[object]], what: str
) -> None:
    """Writes the first half of the block and drops its outcomes, sends the block again maybe sent, and counts the copies."""
    destination.write(context, replace(whole, changes=whole.changes[: max(1, len(whole.changes) // 2)]))
    again = replace(whole, changes=tuple(replace(change, maybe_sent=True) for change in whole.changes))
    found, rest = find_before_write(destination, context, again)
    written = destination.write(context, rest) if rest.changes else Outcomes()
    outcomes_or_retry(again, Outcomes({**written, **found}))
    copies = [str(each) for each in read_back()]
    for change in again.changes:
        count = copies.count(change.key)
        if count != 1:
            raise KitFailure(f"{change.key} is at {destination.name} {count} times after {what}, sent again")


def check_resend_after_crash(
    destination: Destination,
    records: Sequence[Record],
    read_back: Callable[[], Iterable[object]],
    *,
    key: str,
    ctx: Context | None = None,
) -> None:
    """Crashes the destination halfway through writing `records` and sends them again; each must be there once.

    Raises `KitFailure` naming the first key at the destination more or less than once.
    """
    _resend(destination, _context(destination, ctx), _block(records, key), read_back, "a crash halfway through a write")


def check_resend_after_retry(
    destination: Destination,
    records: Sequence[Record],
    read_back: Callable[[], Iterable[object]],
    *,
    key: str,
    ctx: Context | None = None,
) -> None:
    """Has the destination write the first half of `records` and ask to try again, then sends them all again.

    Raises `KitFailure` naming the first key at the destination more or less than once.
    """
    what = "asking to try again halfway through a write"
    _resend(destination, _context(destination, ctx), _block(records, key), read_back, what)


def check_source_resumes(source: Source, *, key: str, ctx: Context | None = None) -> None:
    """Reads the source whole, then resumes it from each read cursor it gave; every later record must come again.

    Raises `KitFailure` when the read does not end with its last block, or names the first key
    lost when the read resumes, and the key it resumed after.
    """
    context = _context(source, ctx)
    blocks = list(source.read(context, None))
    if not blocks or not blocks[-1].last:
        raise KitFailure("the read did not end with a last block, so the hub would decide no deletes")
    for at, block in enumerate(blocks[:-1]):
        resumed = {record_key(record, key) for each in source.read(context, block.cursor) for record in each.records}
        later = [record_key(record, key) for each in blocks[at + 1 :] for record in each.records]
        if lost := [each for each in later if each not in resumed]:
            after = record_key(block.records[-1], key) if block.records else f"block {at + 1}"
            raise KitFailure(f"{lost[0]} is lost when the read resumes after {after}")
