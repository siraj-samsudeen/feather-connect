"""The protocol between a worker's supervisor and its package hosts (engine-workers, design decision 1).

Messages cross the host's standard input and output as one JSON object per line; values JSON
lacks carry a type tag; a line too long, or not a known message, is a `ProtocolError`.
"""

from fcon_server.worker.protocol import Read, decode_message, encode_message


def test_a_read_message_arrives_as_it_was_sent():
    sent = Read(dataset="orders", slice_values={"region": "north"}, position={"page": 3}, block_size=500)

    assert decode_message(encode_message(sent)) == sent
