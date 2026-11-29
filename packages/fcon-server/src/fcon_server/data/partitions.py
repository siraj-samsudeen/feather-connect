"""A dataset's slices in the store, and the `fcon data` command's texts (stored-versions, decision 10).

What a scheme gives (a record's slice values, their spelling, UTC bounds and business name) is
the shared core's (`fcon_sdk.core.partitions`). Here: `parse_scheme` and `parse_slice` read the
`fcon data` command's `--by` and `--slice` texts, and `ensure_partition` gets or makes the
slice's row in `fcon.partition` through the store.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import cast
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from psycopg.types.json import Jsonb

from fcon_sdk.core.partitions import Field, Kind, Scheme, Values, slice_bounds, values_key
from fcon_server.store.tables import PARTITION
from fcon_server.store.transaction import Transaction

_KINDS: tuple[Kind, ...] = ("value", "day", "month", "bucket")


_WHOLE_NUMBER = re.compile(r"-?\d+")


_MONTH = re.compile(r"\d{4}-\d{2}")


@dataclass(frozen=True)
class Partition:
    """A slice's row: its values, their canonical spelling, its UTC bounds, labels and version counter."""

    id: UUID
    dataset_id: UUID
    values: Values
    values_key: str
    starts_at: datetime | None
    ends_at: datetime | None
    labels: dict[str, str]
    last_version_number: int
    row_version: int


def _parse_field(text: str) -> Field:
    """One field of a `--by` text: `shop`, `day:ordered_at`, `month:ordered_at` or `bucket:32`."""
    if ":" not in text:
        return Field(text, "value", text)
    kind, argument = text.split(":", 1)
    if kind not in _KINDS or kind == "value":
        raise ValueError(f"--by: {kind} is not day, month or bucket")
    if kind == "bucket":
        if not argument.isdigit() or int(argument) < 1:
            raise ValueError(f"--by: bucket needs a count of buckets, such as bucket:32, not bucket:{argument}")
        return Field("bucket", "bucket", buckets=int(argument))
    if not argument:
        raise ValueError(f"--by: {kind} needs a time field, such as {kind}:ordered_at")
    return Field(kind, cast(Kind, kind), argument)


def parse_scheme(text: str, time_zone: str = "UTC") -> Scheme:
    """The scheme a `--by` text names, comma-separated, in order; an empty text is no scheme.

    Raises `ValueError`, naming the part, for a text it cannot read or a time zone it does not know.
    """
    try:
        ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, ValueError) as err:
        raise ValueError(f"--time-zone: {time_zone} is not a time zone, such as Europe/Berlin") from err
    fields = tuple(_parse_field(part.strip()) for part in text.split(",") if part.strip())
    return Scheme(fields, time_zone)


def _typed(field: Field, text: str) -> object:
    """A `--slice` value as the slice keeps it: a whole number as a number, a day or month checked."""
    match field.kind:
        case "day":
            try:
                return date.fromisoformat(text).isoformat()
            except ValueError as err:
                raise ValueError(f"--slice: day={text} is not a date such as 2026-10-18") from err
        case "month":
            if not _MONTH.fullmatch(text):
                raise ValueError(f"--slice: month={text} is not a month such as 2026-10")
            return text
        case "bucket":
            if not text.isdigit() or int(text) >= field.buckets:
                raise ValueError(f"--slice: bucket={text} is not a bucket from 0 to {field.buckets - 1}")
            return int(text)
        case _:  # a plain value
            return int(text) if _WHOLE_NUMBER.fullmatch(text) else text


def parse_slice(scheme: Scheme, text: str) -> Values:
    """The typed values a `--slice` text names, such as `shop=12,day=2026-10-18`, one per scheme field.

    Raises `ValueError`, naming the field, for a field missing, unknown or not readable.
    """
    given: dict[str, str] = {}
    for part in text.split(","):
        name, equals, value = part.strip().partition("=")
        if not equals:
            raise ValueError(f"--slice: {name} needs a value, such as {name}=12")
        given[name] = value
    fields = {field.name: field for field in scheme.fields}
    if unknown := sorted(set(given) - set(fields)):
        raise ValueError(f"--slice: {', '.join(unknown)} is not a field of the scheme")
    if missing := [name for name in fields if name not in given]:
        raise ValueError(f"--slice: {', '.join(missing)} is missing")
    return {name: _typed(field, given[name]) for name, field in fields.items()}


_READ = """
    SELECT id, dataset_id, "values", values_key, starts_at, ends_at, labels, last_version_number, row_version
    FROM fcon.partition
    WHERE tenant_id = %(tenant_id)s AND dataset_id = %(dataset_id)s AND values_key = %(values_key)s
"""


def ensure_partition(
    tx: Transaction,
    dataset_id: UUID,
    scheme: Scheme,
    values: Values,
    labels: Mapping[str, str] | None = None,
) -> Partition:
    """The slice's row for these values, made the first time they are seen (`insert_if_absent`).

    `labels`, when given, are kept as the last ones shown: a slice's labels change when code
    shows others.
    """
    key = values_key(values)
    starts_at, ends_at = slice_bounds(scheme, values)
    row = {"dataset_id": dataset_id, "values": Jsonb(values), "values_key": key}
    row |= {"starts_at": starts_at, "ends_at": ends_at, "labels": Jsonb(dict(labels or {}))}
    tx.insert_if_absent(PARTITION, row)
    partition = tx.fetch_one(Partition, _READ, {"dataset_id": dataset_id, "values_key": key})
    if partition is None:  # pragma: no cover - the row is there: inserted now, or found by the unique rule
        raise LookupError(key)
    if labels is not None and partition.labels != dict(labels):
        update = {"labels": Jsonb(dict(labels))}
        row_version = tx.update(PARTITION, {"id": partition.id}, update, partition.row_version)
        return replace(partition, labels=dict(labels), row_version=row_version)
    return partition
