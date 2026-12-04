"""A block of records as it crosses from host to supervisor: an Arrow IPC stream (host-boundary decision 4; #49 rounds 2, 5 and 6).

Each row is a record after the dataset transforms, in the columns `columns` makes, plus two hub
columns: `_fcon_source_key`, the key the record was read with, so the supervisor can refuse a
transform that changed it; and `_fcon_invalid`, the host's shape-check reasons, or null, so an
invalid record is set aside rather than lost. The cursor, deletes and last mark travel in the
frame's header. Decoding validates the stream fully, since the host runs untrusted code.
"""

# pyarrow ships no type information, so pyright cannot follow its calls; the tests check every way in and out.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from fcon_sdk.boundary.columns import column, refuse_hub_names, value_of
from fcon_sdk.boundary.frames import ProtocolError

SOURCE_KEY = "_fcon_source_key"
INVALID = "_fcon_invalid"


@dataclass(frozen=True)
class CrossingRecord:
    """One record crossing: the key it was read with, the record after the transforms, why it fails the shape (or None)."""

    source_key: str
    record: Mapping[str, object]
    invalid: str | None = None


def encode_block(records: Sequence[CrossingRecord]) -> bytes:
    """The records as one Arrow IPC stream; nothing for no records.

    Raises `ValueError` for a field named like the hub's columns (`_fcon_…`).
    """
    if not records:
        return b""
    names = list(dict.fromkeys(name for each in records for name in each.record))
    refuse_hub_names(names)
    columns = [column(name, [each.record.get(name) for each in records]) for name in names]
    fields = [field for field, _ in columns] + [pa.field(SOURCE_KEY, pa.string()), pa.field(INVALID, pa.string())]
    arrays = [array for _, array in columns] + [
        pa.array([each.source_key for each in records], pa.string()),
        pa.array([each.invalid for each in records], pa.string()),
    ]
    table = pa.Table.from_arrays(arrays, schema=pa.schema(fields))
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return sink.getvalue().to_pybytes()


def _table(data: bytes) -> Any:
    """The block's table, read and fully validated; raises `ProtocolError` for one that is not Arrow IPC."""
    try:
        table = pa.ipc.open_stream(pa.py_buffer(data)).read_all()
        table.validate(full=True)
    except pa.ArrowException as err:
        raise ProtocolError("the block is not Arrow IPC") from err
    for name in (SOURCE_KEY, INVALID):
        found = table.schema.field(name) if name in table.schema.names else None
        if found is None or found.type != pa.string():
            raise ProtocolError(f"the block has no {name} column of texts")
    return table


def decode_block(data: bytes) -> list[CrossingRecord]:
    """The records of a crossing block, as they went in; none for an empty body.

    Raises `ProtocolError` for a body that is not Arrow IPC or lacks the hub's columns.
    """
    if not data:
        return []
    table = _table(data)
    fields = {field.name: field for field in table.schema if field.name not in (SOURCE_KEY, INVALID)}
    return [
        CrossingRecord(
            source_key=row[SOURCE_KEY],
            record={name: value_of(field, row[name]) for name, field in fields.items()},
            invalid=row[INVALID],
        )
        for row in table.to_pylist()
    ]
