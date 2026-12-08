"""A block of changes as it crosses to a host for a deliver task, and its outcomes as they come back (engine-tasks, decision 7).

The changes are one Arrow IPC stream: each change's fields as columns, in the encoding of
`columns` (a delete has none), beside the hub's columns: `_fcon_change_id`, `_fcon_op`,
`_fcon_key`, `_fcon_idem` (its idempotency key), `_fcon_known` (the destination's ids of the
key's pieces, JSON text) and `_fcon_maybe_sent`. The outcomes are an Arrow IPC stream of the
columns `change_id`, `status`, `dest_id` and `reason`. Both are validated fully when read, as a
crossing block is (`blocks`); whether the outcomes answer the block is the supervisor's check.
"""

# pyarrow ships no type information, so pyright cannot follow its calls; the tests check every way in and out.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast, get_args

import pyarrow as pa

from fcon_sdk.boundary.blocks import DECODED_CAP, arrow_stream, read_table, rows_of, value_in
from fcon_sdk.boundary.columns import column, refuse_hub_names
from fcon_sdk.boundary.frames import ProtocolError
from fcon_sdk.changes import Change, Op, Outcome

CHANGE_ID = "_fcon_change_id"
OP = "_fcon_op"
KEY = "_fcon_key"
IDEM = "_fcon_idem"
KNOWN = "_fcon_known"
MAYBE_SENT = "_fcon_maybe_sent"
_HUB = {
    CHANGE_ID: pa.string(),
    OP: pa.string(),
    KEY: pa.string(),
    IDEM: pa.string(),
    KNOWN: pa.string(),
    MAYBE_SENT: pa.bool_(),
}
_OPS = frozenset(get_args(Op.__value__))
_OUTCOME_COLUMNS = {"change_id": pa.string(), "status": pa.string(), "dest_id": pa.string(), "reason": pa.string()}


def encode_changes(changes: Sequence[Change]) -> bytes:
    """The changes as one Arrow IPC stream; nothing for no changes.

    Raises `ValueError` for a field named like the hub's columns (`_fcon_…`).
    """
    if not changes:
        return b""
    records = [change.record or {} for change in changes]
    names = list(dict.fromkeys(name for record in records for name in record))
    refuse_hub_names(names)
    columns = [column(name, [record.get(name) for record in records]) for name in names]
    hub = {
        CHANGE_ID: [change.change_id for change in changes],
        OP: [change.op for change in changes],
        KEY: [change.key for change in changes],
        IDEM: [change.idem_key for change in changes],
        KNOWN: [json.dumps(dict(change.dest_ids), sort_keys=True) for change in changes],
        MAYBE_SENT: [change.maybe_sent for change in changes],
    }
    fields = [field for field, _ in columns] + [pa.field(name, kind) for name, kind in _HUB.items()]
    arrays = [array for _, array in columns] + [pa.array(hub[name], kind) for name, kind in _HUB.items()]
    return arrow_stream(fields, arrays)


def _required(row: Mapping[str, Any], name: str) -> Any:
    """A hub column's value in the row; raises `ProtocolError` when it is null."""
    value = row[name]
    if value is None:
        raise ProtocolError(f"a change crossed without its {name}")
    return value


def _known(text: str) -> dict[str, str | None]:
    """The known pieces a change carries: ids by change id; raises `ProtocolError` for anything else."""
    try:
        known = json.loads(text)
    except ValueError, RecursionError:
        known = None
    if not isinstance(known, dict) or not all(
        isinstance(value, str | None) for value in cast(dict[str, object], known).values()
    ):
        raise ProtocolError("a change's known pieces are not ids by change")
    return cast(dict[str, str | None], known)


def _change(row: Mapping[str, Any], fields: Mapping[str, Any]) -> Change:
    """The change a row holds, checked; raises `ProtocolError` for one the hub never sends."""
    op = _required(row, OP)
    if op not in _OPS:
        raise ProtocolError(f"a change's operation is {op}")
    record = None if op == "delete" else {name: value_in(field, row[name]) for name, field in fields.items()}
    return Change(
        _required(row, CHANGE_ID),
        op,
        _required(row, KEY),
        record,
        _required(row, IDEM),
        _known(_required(row, KNOWN)),
        _required(row, MAYBE_SENT),
    )


def decode_changes(data: bytes, cap: int = DECODED_CAP) -> list[Change]:
    """The changes of a crossing block, as they went in; none for an empty body.

    Raises `ProtocolError` for a body that is not Arrow IPC, lacks a hub column, has a type no
    host writes, holds more than `cap` bytes once read, or a change the hub never sends.
    """
    if not data:
        return []
    table = read_table(data, cap, _HUB)
    fields = {field.name: field for field in table.schema if field.name not in _HUB}
    return [_change(row, fields) for row in rows_of(table)]


@dataclass(frozen=True)
class CrossingOutcome:
    """A destination's answer for one change as it crosses: its change id, status, destination id and reason."""

    change_id: str
    status: str
    dest_id: str | None = None
    reason: str | None = None


def encode_outcomes(outcomes: Mapping[str, Outcome]) -> bytes:
    """The outcomes, by change id, as one Arrow IPC stream of the four outcome columns."""
    rows = [(change_id, each.status, each.dest_id, each.reason) for change_id, each in outcomes.items()]
    fields = [pa.field(name, kind) for name, kind in _OUTCOME_COLUMNS.items()]
    arrays = [pa.array([row[at] for row in rows], kind) for at, kind in enumerate(_OUTCOME_COLUMNS.values())]
    return arrow_stream(fields, arrays)


def _outcome(row: Mapping[str, Any]) -> CrossingOutcome:
    """The outcome a row holds; raises `ProtocolError` for one without its change id or status."""
    for name in ("change_id", "status"):
        if row[name] is None:
            raise ProtocolError(f"an outcome crossed without its {name}")
    return CrossingOutcome(row["change_id"], row["status"], row["dest_id"], row["reason"])


def decode_outcomes(data: bytes, cap: int = DECODED_CAP) -> list[CrossingOutcome]:
    """The outcomes of a block, as the host sent them (a stream even for none).

    Raises `ProtocolError` for a body that is not Arrow IPC, has a column other than the four,
    lacks one, holds more than `cap` bytes once read, or an outcome without its change id or status.
    """
    table = read_table(data, cap, _OUTCOME_COLUMNS)
    if other := [name for name in table.schema.names if name not in _OUTCOME_COLUMNS]:
        raise ProtocolError(f"the outcomes' column {other[0]} is not one a host writes")
    return [_outcome(row) for row in rows_of(table)]
