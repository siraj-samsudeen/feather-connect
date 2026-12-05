"""The messages between a worker's supervisor and a package host, one JSON object per line (ADR 0031).

The supervisor writes `Read` and `Stop` to the host's standard input; the host answers with
`Block`, `Done`, `Error` and `Log` on its standard output (engine-workers, design decision 1).
Each line is a JSON object whose `type` names the message. A value JSON has no type for is a
one-member object naming its Python type: `{"$date": "2026-03-01"}`, `{"$datetime": ...}`,
`{"$time": ...}` in ISO 8601, `{"$decimal": "12.00"}` as its own text. So that a record's own
object never reads as a tag, its keys starting with `$` cross with one more `$`.

JSON is data, never code: nothing here unpickles or runs what a package sent. A line that is
too long or not a known message is a `ProtocolError`, which ends the host as crashed.
"""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, cast

from fcon_sdk.values import JsonValue, is_count

LONGEST_LINE = 16 * 1024 * 1024  # bytes: a block of records as one line, set in this build (#45)
LONGEST_LOG_LINE = 4_096  # characters of a host's standard error line kept in the log, set in this build (#45)
NOT_STARTED = 3  # a host's exit code when its package's code could not be loaded: it failed to start (R2.18)


class ProtocolError(Exception):
    """A line from a host that is not a message of this protocol: the supervisor ends that host as crashed."""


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


def _is_text(value: object) -> bool:
    """Whether the value is a text."""
    return isinstance(value, str)


def _is_object(value: object) -> bool:
    """Whether the value is a JSON object."""
    return isinstance(value, dict)


def _is_any_json(value: object) -> bool:
    """Always true: a position or a cursor is the connector's own JSON value."""
    return True


def _are_records(value: object) -> bool:
    """Whether the value is a list of records, each a JSON object."""
    return isinstance(value, list) and all(_is_object(each) for each in cast(list[object], value))


# Each message's fields and what a field must hold, checked before a message is made from a line.
_FIELDS: dict[type[Message], dict[str, Callable[[object], bool]]] = {
    Read: {
        "dataset": _is_text,
        "slice_values": _is_object,
        "position": _is_any_json,
        "block_size": lambda value: is_count(value, 1),
    },
    Stop: {},
    Block: {"records": _are_records, "cursor": _is_any_json, "position": _is_any_json},
    Done: {"records": lambda value: is_count(value, 0)},
    Error: {"error_class": lambda value: value in ("passing", "lasting"), "message": _is_text},
    Log: {"message": _is_text},
}


_DECODERS: dict[str, Callable[[str], object]] = {
    "$date": date.fromisoformat,
    "$datetime": datetime.fromisoformat,
    "$time": time.fromisoformat,
    "$decimal": Decimal,
}


def _to_json(value: object) -> object:
    """The value in its JSON form: tagged where JSON has no type for it, its objects' `$` keys escaped."""
    match value:
        case dict():
            items = cast(dict[str, object], value).items()
            return {("$" + key if key.startswith("$") else key): _to_json(each) for key, each in items}
        case list():
            return [_to_json(each) for each in cast(list[object], value)]
        case datetime():  # before date: a datetime is a date too
            return {"$datetime": value.isoformat()}
        case date():
            return {"$date": value.isoformat()}
        case time():
            return {"$time": value.isoformat()}
        case Decimal():
            return {"$decimal": str(value)}
        case _:
            return value


def _untagged(body: dict[str, object]) -> object:
    """The value a type-tagged JSON object stands for, or the object with its escaped `$` keys restored."""
    if len(body) == 1:
        [(key, value)] = body.items()
        if key in _DECODERS:
            return _DECODERS[key](str(value))
    return {(key.removeprefix("$") if key.startswith("$$") else key): each for key, each in body.items()}


def encode_message(message: Message) -> bytes:
    """The message as one line of JSON, ending in a newline."""
    return (json.dumps(_to_json({"type": _NAMES[type(message)], **asdict(message)})) + "\n").encode()


def decode_message(line: bytes) -> Message:
    """The message one line of JSON holds.

    Raises `ProtocolError` when the line is longer than `LONGEST_LINE`, is not UTF-8 JSON, or is
    not an object naming a known message with exactly that message's fields, each of its type.
    """
    if len(line) > LONGEST_LINE:
        raise ProtocolError(f"a line of {len(line)} bytes is longer than {LONGEST_LINE}")
    body = _parsed(line)
    if not isinstance(body, dict):
        raise ProtocolError("the line is not a JSON object")
    fields = cast(dict[str, object], body)
    kind = _KINDS.get(str(fields.pop("type", None)))
    if kind is None:
        raise ProtocolError("the line does not name a known message")
    checks = _FIELDS[kind]
    if fields.keys() != checks.keys():
        raise ProtocolError(f"a {_NAMES[kind]} message has the fields {sorted(checks)}, not {sorted(fields)}")
    for name, holds in checks.items():
        if not holds(fields[name]):
            raise ProtocolError(f"a {_NAMES[kind]} message's {name} is not of its type")
    return kind(**cast(dict[str, Any], fields))  # Any: each field was checked against its type above


def _parsed(line: bytes) -> object:
    """The JSON value of the line, its tagged values decoded; `ProtocolError` when it is not UTF-8 JSON."""
    try:
        return json.loads(line, object_hook=_untagged)
    except (ValueError, InvalidOperation) as error:  # ValueError covers bad JSON, UTF-8 and ISO 8601
        raise ProtocolError(f"the line is not JSON as this protocol writes it: {error}") from error


def log_line_from_stderr(raw: bytes) -> str:
    """The text of one line a host wrote to its standard error, for the worker's log, cut at `LONGEST_LOG_LINE`.

    Bytes that are not UTF-8 (a package's own output, a Windows code page) become U+FFFD rather than an error.
    """
    return raw.decode(errors="replace")[:LONGEST_LOG_LINE].rstrip("\r\n")
