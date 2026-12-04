"""The protocol between a worker's supervisor and its package hosts (engine-workers, design decision 1).

Messages cross the host's standard input and output as one JSON object per line; values JSON
lacks carry a type tag; a line too long, or not a known message, is a `ProtocolError`.
"""

import pytest

from fcon_server.worker.protocol import Block, Done, Error, Log, Message, Read, Stop, decode_message, encode_message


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
