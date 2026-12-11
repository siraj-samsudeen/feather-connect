"""The core's route transform rule: what a route sends for one source change (`fcon_sdk.core.route_pieces`; spec route-transforms)."""

import logging
from collections.abc import Mapping
from dataclasses import replace

import pytest

import fcon_sdk as fc
from fcon_sdk.changes import Op
from fcon_sdk.core.keys import change_id, idem_key
from fcon_sdk.core.route_pieces import RouteShaping, block_pieces, route_pieces

BLOCK = "d1:0"
ITEMS = ("pen", "ink")

# The destination's ids of an order sent as two lines.
STORED: dict[str, str | None] = {"1001#0": "line-0", "1001#1": "line-1"}


def order(op: Op = "upsert", stored: Mapping[str, str | None] | None = None) -> fc.Change:
    """Order 1001's change; a delete carries the order's last stored content, as the hub sends it."""
    record = {"order_id": "1001", "customer_id": "7", "total": 12.5}
    return fc.Change(change_id("1001"), op, "1001", record, idem_key(BLOCK, change_id("1001")), stored or {})


def sent(pieces: list[fc.Change]) -> list[tuple[str, str, str]]:
    """The operation, `change_id` and idempotency key of each piece sent."""
    return [(piece.op, piece.change_id, piece.idem_key) for piece in pieces]


def to_cents(change: fc.Change, ctx: fc.Context) -> fc.Change:
    return replace(change, record={**(change.record or {}), "total": 1250})


def one_line_per_item(change: fc.Change, ctx: fc.Context) -> list[fc.Change]:
    return [replace(change, record={"order_id": change.key, "item": item}) for item in ITEMS]


def under_the_crm_key(change: fc.Change, ctx: fc.Context) -> fc.Change:
    record = change.record or {}
    return replace(change, record={**record, "crm_key": f"{record['customer_id']}-{record['order_id']}"})


def leave_out(change: fc.Change, ctx: fc.Context) -> object:
    return fc.Skip


def oops(change: fc.Change, ctx: fc.Context) -> object:
    return "oops"


def test_a_route_without_transforms_sends_the_change_itself(ctx: fc.Context):
    assert route_pieces(order(), [], ctx, BLOCK) == [order()]


def test_a_transforms_change_is_sent_in_place_of_the_source_change(ctx: fc.Context):
    assert route_pieces(order(), [to_cents], ctx, BLOCK) == [to_cents(order(), ctx)]


def test_a_change_the_transform_skips_sends_nothing(ctx: fc.Context):
    assert route_pieces(order(), [leave_out], ctx, BLOCK) == []


def test_each_piece_of_a_split_has_its_own_change_id_and_idempotency_key(ctx: fc.Context):
    pieces = route_pieces(order(), [one_line_per_item], ctx, BLOCK)
    ids = [(piece.change_id, piece.idem_key) for piece in pieces]
    assert ids == [(f"1001#{n}", idem_key(BLOCK, f"1001#{n}")) for n in (0, 1)]


def test_each_transform_runs_on_every_piece_the_one_before_made(ctx: fc.Context):
    pieces = route_pieces(order(), [one_line_per_item, to_cents], ctx, BLOCK)
    assert [piece.record for piece in pieces] == [{"order_id": "1001", "item": item, "total": 1250} for item in ITEMS]


def test_a_list_for_a_delete_is_refused(ctx: fc.Context):
    with pytest.raises(
        TypeError, match="1001: a route transform returned a list for a delete, and a delete cannot be split"
    ):
        route_pieces(order("delete"), [one_line_per_item], ctx, BLOCK)


def test_a_value_that_is_not_a_change_is_refused(ctx: fc.Context):
    with pytest.raises(
        TypeError, match="1001: a route transform returned 'oops', not a change, a list of changes or Skip"
    ):
        route_pieces(order(), [oops], ctx, BLOCK)


def test_a_piece_the_record_no_longer_makes_gets_a_delete(ctx: fc.Context):
    pieces = route_pieces(order(stored=STORED), [], ctx, BLOCK)
    assert sent(pieces) == [
        ("upsert", "1001#0", idem_key(BLOCK, "1001#0")),
        ("delete", "1001#1", idem_key(BLOCK, "1001#1")),
    ]


def test_a_piece_delete_bypasses_the_transform(ctx: fc.Context):
    pieces = route_pieces(order(stored=STORED), [to_cents], ctx, BLOCK)
    assert [piece.record for piece in pieces if piece.op == "delete"] == [None]


def test_a_delete_reaches_the_transform_with_the_keys_last_content(ctx: fc.Context):
    pieces = route_pieces(order("delete", {"1001#0": "c-1"}), [under_the_crm_key], ctx, BLOCK)
    assert [(piece.op, (piece.record or {}).get("crm_key")) for piece in pieces] == [("delete", "7-1001")]


def test_a_mapped_delete_becomes_one_delete_per_stored_piece(ctx: fc.Context):
    pieces = route_pieces(order("delete", STORED), [to_cents], ctx, BLOCK)
    assert sent(pieces) == [("delete", piece, idem_key(BLOCK, piece)) for piece in STORED]


def test_a_delete_of_a_key_never_sent_sends_nothing(ctx: fc.Context):
    assert route_pieces(order("delete"), [], ctx, BLOCK) == []


def test_a_delete_the_transform_skips_skips_every_piece(ctx: fc.Context):
    assert route_pieces(order("delete", STORED), [leave_out], ctx, BLOCK) == []


# -- what is logged ---------------------------------------------------------------------------------


def test_the_piece_deletes_of_a_block_are_counted_in_one_line(ctx: fc.Context, caplog: pytest.LogCaptureFixture):
    other = replace(order(stored=STORED), key="1002", change_id="1002#0", dest_ids={"1002#0": "a", "1002#2": "b"})
    caplog.set_level(logging.INFO, logger="fcon.test")

    block_pieces([order(stored=STORED), other], RouteShaping([], [], "order_id"), ctx, BLOCK)

    assert [record.getMessage() for record in caplog.records] == [f"block {BLOCK}: 2 pieces no longer made, deleted"]


def test_a_block_without_piece_deletes_logs_nothing(ctx: fc.Context, caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.INFO, logger="fcon.test")

    block_pieces([order("delete", STORED)], RouteShaping([], [], "order_id"), ctx, BLOCK)

    assert caplog.records == []
