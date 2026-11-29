"""Fingerprints: whether a record changed, as SHA-256 of one canonical JSON form (#49, `fcon_core`).

Record state keeps each record's fingerprint; the server's reading and sealing, and the in-memory
engine, compare a record's new one with it (stored-versions, decision 11). The form is JSON with
keys sorted and no spaces, written by one `json.dumps` per record. A value JSON has no type for is
written as a one-member object that names its type, so it never spells the same as a string: a
decimal as its own text, `{"$decimal":"12.00"}`, so `12.00` stays `12.00`; a time as
`{"$time":...}` in UTC ISO 8601 (a time without an offset is taken as UTC); a date as
`{"$date":...}` in ISO 8601. `1` and `1.0` differ. When the dataset declares a shape, only its
fields count.
"""

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import cast


def _tagged(value: object) -> object:
    """The JSON form of a value `json` has no type for: tagged with its type, or a mapping as a dict.

    Raises `TypeError` for a value with no JSON form, such as a set.
    """
    match value:
        case Decimal():
            return {"$decimal": str(value)}
        case datetime():
            moment = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
            return {"$time": moment.astimezone(UTC).isoformat()}
        case date():
            return {"$date": value.isoformat()}
        case Mapping():
            return dict(cast(Mapping[str, object], value))  # a mapping that is not a dict
        case _:
            raise TypeError(f"a {type(value).__name__} has no JSON form for a fingerprint")


# Kept, not made per call as `json.dumps` with options does: it is made once per record read.
_ENCODER = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_tagged)


def canonical_json(value: object) -> str:
    """The one JSON spelling of `value`: keys sorted, no spaces, decimals, times and dates tagged.

    Raises `TypeError` for a value with no JSON form, such as a set.
    """
    return _ENCODER.encode(value)


def fingerprint(record: Mapping[str, object], shape: Sequence[str] | None = None) -> bytes:
    """The record's 32-byte SHA-256 fingerprint, over the shape's fields when one is declared.

    A declared field the record lacks counts as null.
    """
    counted = record if shape is None else {field: record.get(field) for field in shape}
    return hashlib.sha256(canonical_json(counted).encode()).digest()


def record_fingerprint(
    record: Mapping[str, object], shape: Sequence[str] | None, exclude: Collection[str] = ()
) -> bytes:
    """The record's fingerprint, a field that is null counted as absent, the `exclude` fields left out.

    A block has a column for every field of any of its records, so a record read back from one
    has a null for each field it lacked; leaving nulls out gives it the fingerprint it was read
    with. `exclude` names fields that change on every read (#31 point 5, `fingerprint_exclude`).
    """
    if shape is not None:
        return fingerprint(record, [field for field in shape if field not in exclude])
    return fingerprint({name: value for name, value in record.items() if value is not None and name not in exclude})
