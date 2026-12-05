"""Secrets at the boundary: which ones a task gets, and stripping their values from what leaves (host-boundary decision 5; R2.17).

`secrets_for_task` picks, from an environment's secret values, only those a connector's settings
schema names (the schema the catalog stores, never the host's say-so). A `Redactor` replaces each
exact value of `SHORTEST` characters or more with `MASK` in a text, or in every text inside a
record; shorter values would mangle ordinary words, and `Secret` itself never prints its value.
"""

from collections.abc import Iterable, Mapping
from typing import Any, cast

MASK = "****"
SHORTEST = 4


def secrets_for_task(settings_schema: Mapping[str, Any] | None, values: Mapping[str, str]) -> dict[str, str]:
    """The secret values a connector's task gets: those its settings schema names (`x-fcon-secret`) and `values` has."""
    if settings_schema is None:
        return {}
    properties = cast(Mapping[str, Mapping[str, Any]], settings_schema.get("properties", {}))
    names = {each["x-fcon-secret"] for each in properties.values() if "x-fcon-secret" in each}
    return {name: values[name] for name in sorted(names) if name in values}


class Redactor:
    """Strips one task's secret values from texts and records: each exact value becomes `MASK`."""

    def __init__(self, values: Iterable[str] = ()) -> None:
        self._values = sorted({value for value in values if len(value) >= SHORTEST}, key=len, reverse=True)

    def joined(self, values: Iterable[str]) -> Redactor:
        """A redactor that masks these values as well as this one's."""
        return Redactor([*self._values, *values])

    def text(self, text: str) -> str:
        """The text with every secret value masked; the longest first, so one value inside another goes whole."""
        for value in self._values:
            text = text.replace(value, MASK)
        return text

    def value(self, value: object) -> object:
        """A value with every text in it masked: texts, and the texts inside lists, tuples and mappings, keys too."""
        if not self._values:
            return value
        match value:
            case str():
                return self.text(value)
            case Mapping():
                items = cast(Mapping[object, object], value).items()
                return {self.value(key): self.value(each) for key, each in items}
            case list() | tuple():
                return [self.value(each) for each in cast(Iterable[object], value)]
            case _:
                return value
