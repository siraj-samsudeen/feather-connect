"""The core's route transform rule: what a route sends for one source change (`fcon_sdk.core.route_pieces`; spec route-transforms)."""

from dataclasses import replace

import pytest

import fcon_sdk as fc
from fcon_sdk.changes import Op
from fcon_sdk.core.keys import change_id, idem_key
from fcon_sdk.core.route_pieces import route_pieces

BLOCK = "d1:0"
ITEMS = ("pen", "ink")


def order(op: Op = "upsert") -> fc.Change:
    record = None if op == "delete" else {"order_id": "1001", "total": 12.5}
    return fc.Change(change_id("1001"), op, "1001", record, idem_key(BLOCK, change_id("1001")))


def to_cents(change: fc.Change, ctx: fc.Context) -> fc.Change:
    return replace(change, record={**(change.record or {}), "total": 1250})


def one_line_per_item(change: fc.Change, ctx: fc.Context) -> list[fc.Change]:
    return [replace(change, record={"order_id": change.key, "item": item}) for item in ITEMS]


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
    with pytest.raises(TypeError, match="1001: a route transform returned a list for a delete, which cannot be split"):
        route_pieces(order("delete"), [one_line_per_item], ctx, BLOCK)


def test_a_value_that_is_not_a_change_is_refused(ctx: fc.Context):
    with pytest.raises(
        TypeError, match="1001: a route transform returned 'oops', not a change, a list of changes or Skip"
    ):
        route_pieces(order(), [oops], ctx, BLOCK)
