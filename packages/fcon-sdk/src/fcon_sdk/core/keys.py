"""Keys: a record's key as record state keeps it (#49, `fcon_core`)."""

from collections.abc import Mapping


def record_key(record: Mapping[str, object], key_field: str) -> str:
    """The record's key as record state keeps it: the key field's value as text.

    Raises `ValueError` when the record has no value for the key field.
    """
    value = record.get(key_field)
    if value is None:
        raise ValueError(f"a record has no {key_field}, the dataset's key")
    return str(value)

