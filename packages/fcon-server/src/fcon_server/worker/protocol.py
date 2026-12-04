"""The messages between a worker's supervisor and a package host, one JSON object per line (ADR 0031).

The supervisor writes them to the host's standard input and reads the host's answers from its
standard output (engine-workers, design decision 1). JSON is data, never code: nothing here
unpickles or runs what a package sent.
"""

import json
from dataclasses import asdict, dataclass

from fcon_sdk.values import JsonValue


@dataclass(frozen=True)
class Read:
    """Supervisor to host: read one block size at a time from the dataset's slice, from the position."""

    dataset: str
    slice_values: dict[str, JsonValue]
    position: JsonValue
    block_size: int


type Message = Read


def encode_message(message: Message) -> bytes:
    """The message as one line of JSON, ending in a newline."""
    return (json.dumps({"type": "read", **asdict(message)}) + "\n").encode()


def decode_message(line: bytes) -> Message:
    """The message one line of JSON holds."""
    body = json.loads(line)
    del body["type"]
    return Read(**body)
