"""The protocol between a worker's supervisor and its package hosts (engine-workers, design decision 1).

Messages cross the host's standard input and output as one JSON object per line; values JSON
lacks carry a type tag; a line too long, or not a known message, is a `ProtocolError`.
"""

from datetime import UTC, date, datetime, time
from decimal import Decimal

import pytest

from fcon_server.worker.protocol import (
    LONGEST_LINE,
    LONGEST_LOG_LINE,
    Block,
    Done,
    Error,
    Log,
    Message,
    ProtocolError,
    Read,
    Stop,
    decode_message,
    encode_message,
    log_line_from_stderr,
)

EVERY_KIND: list[Message] = [
    Read(dataset="orders", slice_values={"region": "north"}, position={"page": 3}, block_size=500),
    Stop(),
    Block(records=[{"order_id": 1, "note": None}], cursor={"page": 4}, position={"page": 4}),
    Done(records=1),
    Error(error_class="passing", message="the source timed out"),
    Log(message="read page 4"),
]


@pytest.mark.parametrize("sent", EVERY_KIND, ids=lambda message: type(message).__name__)
def test_each_kind_of_message_arrives_as_it_was_sent(sent: Message):
    assert decode_message(encode_message(sent)) == sent


def test_a_records_dates_times_and_decimals_keep_their_types():
    record: dict[str, object] = {
        "ordered_on": date(2026, 3, 1),
        "paid_at": datetime(2026, 3, 1, 9, 30, tzinfo=UTC),
        "opens": time(8, 0),
        "total": Decimal("12.00"),
        "lines": [{"price": Decimal("0.10")}],
    }
    sent = Block(records=[record], cursor=None, position=None)

    received = decode_message(encode_message(sent))

    assert received == sent
    assert isinstance(received, Block)
    assert str(received.records[0]["total"]) == "12.00"


def test_a_records_own_object_shaped_like_a_type_tag_stays_an_object():
    sent = Block(records=[{"note": {"$date": "2026-03-01"}, "$$price": "$1"}], cursor=None, position=None)

    assert decode_message(encode_message(sent)) == sent


def test_a_line_over_the_size_limit_is_refused():
    line = encode_message(Log(message="x" * LONGEST_LINE))

    with pytest.raises(ProtocolError, match="longer than"):
        decode_message(line)


@pytest.mark.parametrize(
    "line",
    [
        b'{"type": "delete_everything"}\n',
        b'{"message": "no type"}\n',
        b'{"type": "log"}\n',
        b'{"type": "log", "message": "hi", "extra": 1}\n',
        b"not json\n",
        b'["log", "a list"]\n',
        b'{"type": "done", "records": {"$date": "not a date"}}\n',
        b'{"type": "log", "message": "\xff"}\n',
        b'{"type": "done", "records": {"$decimal": "twelve"}}\n',
    ],
    ids=[
        "unknown type",
        "no type",
        "missing field",
        "extra field",
        "not JSON",
        "not an object",
        "bad date",
        "not UTF-8",
        "bad decimal",
    ],
)
def test_a_line_that_is_not_a_known_message_is_refused(line: bytes):
    with pytest.raises(ProtocolError):
        decode_message(line)


@pytest.mark.parametrize(
    "line",
    [
        b'{"type": "read", "dataset": 7, "slice_values": {}, "position": null, "block_size": 500}\n',
        b'{"type": "read", "dataset": "orders", "slice_values": [], "position": null, "block_size": 500}\n',
        b'{"type": "read", "dataset": "orders", "slice_values": {}, "position": null, "block_size": 0}\n',
        b'{"type": "block", "records": "many", "cursor": null, "position": null}\n',
        b'{"type": "block", "records": [1, 2], "cursor": null, "position": null}\n',
        b'{"type": "done", "records": true}\n',
        b'{"type": "done", "records": -1}\n',
        b'{"type": "error", "error_class": "forever", "message": "no"}\n',
        b'{"type": "error", "error_class": "passing", "message": null}\n',
        b'{"type": "log", "message": ["a", "list"]}\n',
    ],
    ids=[
        "dataset not text",
        "slice values not an object",
        "block size under one",
        "records not a list",
        "a record not an object",
        "count a boolean",
        "count under zero",
        "unknown error class",
        "error message not text",
        "log message not text",
    ],
)
def test_a_message_whose_field_has_the_wrong_type_is_refused(line: bytes):
    with pytest.raises(ProtocolError):
        decode_message(line)


def test_a_line_of_a_hosts_standard_error_is_logged_without_its_line_ending():
    assert log_line_from_stderr(b"Traceback (most recent call last):\r\n") == "Traceback (most recent call last):"


def test_a_long_line_of_a_hosts_standard_error_is_cut_at_the_cap():
    assert log_line_from_stderr(b"x" * (LONGEST_LOG_LINE + 10)) == "x" * LONGEST_LOG_LINE


def test_a_line_of_a_hosts_standard_error_that_is_not_utf8_is_still_logged():
    assert log_line_from_stderr(b"caf\xe9") == "caf\ufffd"
