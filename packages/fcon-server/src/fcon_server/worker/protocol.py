"""The messages between a worker's supervisor and a package host, one JSON object per line (ADR 0031).

The supervisor writes `Read` and `Stop` to the host's standard input; the host answers with
`Block`, `Done`, `Error` and `Log` on its standard output (engine-workers, design decision 1).
Each line is a JSON object whose `type` names the message. A value JSON has no type for is a
one-member object naming its Python type: `{"$date": "2026-03-01"}`, `{"$datetime": ...}`,
`{"$time": ...}` in ISO 8601, `{"$decimal": "12.00"}` as its own text. JSON is data, never code: nothing
here unpickles or runs what a package sent.
"""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from decimal import Decimal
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


_DECODERS: dict[str, Callable[[str], object]] = {
    "$date": date.fromisoformat,
    "$datetime": datetime.fromisoformat,
    "$time": time.fromisoformat,
    "$decimal": Decimal,
}


def _tagged(value: object) -> dict[str, str]:
    """The type-tagged JSON form of a value JSON has no type for."""
    match value:
        case datetime():  # before date: a datetime is a date too
            return {"$datetime": value.isoformat()}
        case date():
            return {"$date": value.isoformat()}
        case time():
            return {"$time": value.isoformat()}
        case Decimal():
            return {"$decimal": str(value)}
        case _:
            raise TypeError(f"a {type(value).__name__} has no form in the protocol")


def _untagged(body: dict[str, object]) -> object:
    """The value a type-tagged JSON object stands for, or the object itself when it carries no tag."""
    if len(body) == 1:
        [(key, value)] = body.items()
        if key in _DECODERS:
            return _DECODERS[key](str(value))
    return body


def encode_message(message: Message) -> bytes:
    """The message as one line of JSON, ending in a newline."""
    return (json.dumps({"type": _NAMES[type(message)], **asdict(message)}, default=_tagged) + "\n").encode()


def decode_message(line: bytes) -> Message:
    """The message one line of JSON holds."""
    body = json.loads(line, object_hook=_untagged)
    kind = _KINDS[body.pop("type")]
    return kind(**body)
