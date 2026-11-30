"""Findings, and the one report every project command gives (#49 point 7; design decision 4; ADR 0027).

A finding is `{level, code, where, message, fix}`: a `FlowCodeError` with its level. A report
holds a command's findings, the lines it says, and its own data for JSON. In text it is printed
through the error helper (`fcon_cli.problems.Problem`, convention 2); with `--json` as one JSON
object whose form `docs/project-commands.md` documents (fields are only ever added; removing or
renaming one raises `SCHEMA`). The exit code is 0 when no finding is an error, 1 when one is,
and 2 when the command was used wrongly. A finding never carries a secret's value.
"""

import json
from dataclasses import dataclass, field
from typing import TextIO

from fcon_cli.problems import Level, Problem
from fcon_sdk import FlowCodeError

SCHEMA = 1  # the JSON form's version (docs/project-commands.md)
FINE = 0
FAILING = 1
USED_WRONGLY = 2


@dataclass(frozen=True)
class Finding:
    """One thing a command found: how serious, what kind (`code`), where, what is wrong, and how to fix it."""

    level: Level
    code: str
    where: str
    message: str
    fix: str

    @classmethod
    def of(cls, err: FlowCodeError, level: Level = Level.ERROR) -> Finding:
        """The finding a flow library's error is, at `level`."""
        return cls(level, err.code, err.where, err.message, err.fix)

    def problem(self) -> Problem:
        """The finding as the error helper prints it: where, what and its code, then the fix."""
        return Problem(self.level, f"{self.where}: {self.message} [{self.code}].", (self.fix,))

    def as_json(self) -> dict[str, str]:
        """The finding as the JSON form spells it."""
        return {
            "level": str(self.level),
            "code": self.code,
            "where": self.where,
            "message": self.message,
            "fix": self.fix,
        }


class UsedWronglyError(Exception):
    """A command used wrongly (a bad argument, no project, an unknown flow): it stops with this finding, exit 2."""

    def __init__(self, code: str, where: str, message: str, fix: str) -> None:
        super().__init__(f"{where}: {message}")
        self.finding = Finding(Level.ERROR, code, where, message, fix)


def plural(count: int, word: str) -> str:
    """A count and its word: "1 error", "2 errors"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


@dataclass
class Report:
    """What one command found and did: its findings, the lines it says, its data for JSON, and its closing line."""

    command: str
    findings: list[Finding] = field(default_factory=list[Finding])
    lines: list[str] = field(default_factory=list[str])
    data: dict[str, object] = field(default_factory=dict[str, object])
    closing: str | None = None
    used_wrongly: bool = False

    def add(self, finding: Finding) -> None:
        """Adds a finding."""
        self.findings.append(finding)

    def add_error(self, err: FlowCodeError) -> None:
        """Adds the flow library's error as an error finding."""
        self.add(Finding.of(err))

    def stop(self, err: UsedWronglyError) -> None:
        """Records that the command was used wrongly, with the reason as its finding."""
        self.add(err.finding)
        self.used_wrongly = True

    def count(self, level: Level) -> int:
        """How many findings are of `level`."""
        return sum(1 for each in self.findings if each.level is level)

    @property
    def ok(self) -> bool:
        """Whether no finding is an error."""
        return self.count(Level.ERROR) == 0

    @property
    def exit_code(self) -> int:
        """2 when used wrongly, 1 when a finding is an error, else 0 (warnings included)."""
        if self.used_wrongly:
            return USED_WRONGLY
        return FINE if self.ok else FAILING

    def as_json(self) -> dict[str, object]:
        """The report as the JSON form spells it."""
        return {
            "schema": SCHEMA,
            "command": self.command,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "findings": [each.as_json() for each in self.findings],
            **self.data,
        }

    def print(self, out: TextIO, *, as_json: bool) -> None:
        """Prints the report on `out`: one JSON object, or its lines, its findings and its closing line."""
        if as_json:
            print(json.dumps(self.as_json(), ensure_ascii=False), file=out)
            return
        for line in self.lines:
            print(line, file=out)
        for finding in self.findings:
            print(finding.problem().text(), file=out)
        if self.closing:
            print(self.closing, file=out)
