"""The messages between a worker's supervisor and a package host, one JSON object per line (ADR 0031).

The supervisor writes `Read` and `Stop` to the host's standard input; the host answers with
`Block`, `Done`, `Error` and `Log` on its standard output (engine-workers, design decision 1).
Each line is a JSON object whose `type` names the message. JSON is data, never code: nothing
here unpickles or runs what a package sent.
"""

import json
from dataclasses import asdict, dataclass
from typing import Literal

from fcon_sdk.values import JsonValue


@dataclass(frozen=True)
class Read:
    """Supervisor to host: read the dataset's slice from the position, a block size of records at a time."""

    dataset: str
    slice_values: dict[str, JsonValue]
    position: JsonValue
    block_size: int


@dataclass(frozen=True)
class Stop:
    """Supervisor to host: finish and leave."""


@dataclass(frozen=True)
class Block:
    """Host to supervisor: one block of records, with where the source and the read are after it."""

    records: list[dict[str, object]]
    cursor: JsonValue
    position: JsonValue


@dataclass(frozen=True)
class Done:
    """Host to supervisor: the read finished, having read this many records."""

    records: int


@dataclass(frozen=True)
class Error:
    """Host to supervisor: the read failed, with an error that passes (try again) or lasts (fail the task)."""

    error_class: Literal["passing", "lasting"]
    message: str


@dataclass(frozen=True)
class Log:
    """Host to supervisor: a line for the worker's log."""

    message: str


type Message = Read | Stop | Block | Done | Error | Log

_KINDS: dict[str, type[Message]] = {
    "read": Read,
    "stop": Stop,
    "block": Block,
    "done": Done,
    "error": Error,
    "log": Log,
}
_NAMES = {kind: name for name, kind in _KINDS.items()}


def encode_message(message: Message) -> bytes:
    """The message as one line of JSON, ending in a newline."""
    return (json.dumps({"type": _NAMES[type(message)], **asdict(message)}) + "\n").encode()


def decode_message(line: bytes) -> Message:
    """The message one line of JSON holds."""
    body = json.loads(line)
    kind = _KINDS[body.pop("type")]
    return kind(**body)
