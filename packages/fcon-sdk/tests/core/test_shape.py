"""The shape check: each record against the declared fields and types, set aside or failing the read (R4.5; `fcon_sdk.core.shape`)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from fcon_sdk.core.shape import (
    check_records,
    fingerprinted_fields,
    invalid_reasons,
    read_shape,
    shape_json,
)

ORDER_SHAPE = read_shape({"order_id": int, "total": Decimal, "note": str | None})


def test_a_record_that_fits_has_no_reasons():
    assert invalid_reasons(ORDER_SHAPE, {"order_id": 1001, "total": Decimal("12.00"), "extra": "kept"}) == []


def test_a_missing_field_and_a_null_one_are_told_apart():
    assert invalid_reasons(ORDER_SHAPE, {"order_id": None}) == ["order_id is null", "total is missing"]


def test_a_field_of_another_type_says_what_it_is_and_what_is_expected():
    assert invalid_reasons(ORDER_SHAPE, {"order_id": "1001", "total": 12.0}) == [
        "order_id is a text, not a whole number",
        "total is a number, not a decimal",
    ]


@pytest.mark.parametrize(
    ("kind", "good", "bad", "reason"),
    [
        (int, 1, True, "field is true or false, not a whole number"),
        (float, 1, "1.5", "field is a text, not a number"),
        (bool, False, 0, "field is a whole number, not true or false"),
        (date, date(2026, 10, 18), datetime(2026, 10, 18, tzinfo=UTC), "field is a time, not a date"),
        (datetime, datetime(2026, 10, 18, tzinfo=UTC), date(2026, 10, 18), "field is a date, not a time"),
        (dict, {"a": 1}, [1], "field is a list, not an object"),
        (list, (1, 2), {"a": 1}, "field is an object, not a list"),
        (str, "a", b"a", "field is a bytes, not a text"),
    ],
)
def test_each_kind_takes_its_values_and_refuses_others(kind: type, good: object, bad: object, reason: str):
    shape = read_shape({"field": kind})

    assert invalid_reasons(shape, {"field": good}) == []
    assert invalid_reasons(shape, {"field": bad}) == [reason]


def test_a_type_a_shape_cannot_check_is_refused_naming_the_field():
    with pytest.raises(ValueError, match="tags"):
        read_shape({"tags": set})


def test_a_union_of_two_types_is_refused():
    with pytest.raises(ValueError, match="code"):
        read_shape({"code": int | str})


def test_the_shape_is_spelled_for_the_catalog():
    assert shape_json(ORDER_SHAPE) == {
        "order_id": {"kind": "integer", "optional": False},
        "total": {"kind": "decimal", "optional": False},
        "note": {"kind": "text", "optional": True},
    }


def test_an_invalid_record_is_set_aside_with_its_reasons_while_the_rest_go_on():
    good = {"order_id": 1001, "total": Decimal("12.00")}

    verdict = check_records(ORDER_SHAPE, [good, {"order_id": 1002}], "order_id", fail_read=False)

    assert verdict.passing == (good,)
    assert verdict.set_aside == (("1002", ("total is missing",)),)
    assert verdict.failure is None


def test_when_the_flow_asks_an_invalid_record_fails_the_whole_read():
    good = {"order_id": 1001, "total": Decimal("12.00")}

    verdict = check_records(ORDER_SHAPE, [good, {"total": "x"}], "order_id", fail_read=True)

    assert verdict.passing == ()
    assert verdict.failure == "record (no key): order_id is missing; total is a text, not a decimal"


def test_a_fingerprint_covers_the_shapes_fields_less_those_left_out():
    assert fingerprinted_fields(ORDER_SHAPE, exclude=("note",)) == ("order_id", "total")
    assert fingerprinted_fields(None) is None
