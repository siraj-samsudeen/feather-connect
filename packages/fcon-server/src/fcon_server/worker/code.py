"""Whether a package folder's code is the version the catalog recorded (running-work, "Only matching code is hosted").

The worker checks each package it is asked to host before it starts. The code's definitions are
read by `describe` in a process of its own, with a host's environment (ADR 0031): package code
never runs in the worker's process, which holds the database address. Their checksum is the one
`fcon catalog record` computes (`fcon_server.catalog.definitions`).
"""

import os
import subprocess
import sys
from pathlib import Path

from fcon_server.catalog.definitions import parse_definitions
from fcon_server.catalog.recording import recorded_checksum
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.worker.environment import host_environment
from fcon_server.worker.heartbeats import Hosted

READ_DEFINITIONS_WITHIN_S = 60  # importing a package's code, as a host starting does


class CodeNotReadError(Exception):
    """The package's code could not be imported, or declares something wrong: `reason` is its last error line."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CodeDiffersError(Exception):
    """The package's code is not the code of the version the catalog recorded: record it first."""


def code_checksum(source: Path, module: str, *, package: str, version: str) -> str:
    """The checksum of the definitions the package's code in `source` declares, as `package` at `version`.

    Raises `CodeNotReadError` when the code cannot be imported or its declarations are wrong.
    """
    environment = host_environment(os.environ, source, is_windows=sys.platform == "win32")
    done = subprocess.run(  # noqa: S603 - this Python, our own module, the package's names as arguments
        [sys.executable, "-m", "fcon_server.worker.describe", module, package, version],
        cwd=source,
        env=environment,
        capture_output=True,
        timeout=READ_DEFINITIONS_WITHIN_S,
        check=False,
    )
    if done.returncode != 0:
        lines = done.stderr.decode(errors="replace").strip().splitlines()
        raise CodeNotReadError((lines or [f"it ended with exit code {done.returncode}"])[-1])
    return parse_definitions(done.stdout).checksum


def check_code(store: Store, context: Context, source: Path, module: str, hosted: Hosted) -> None:
    """Refuses package code in `source` that is not what the catalog recorded as that package version.

    Raises `CodeDiffersError` when its definitions' checksum differs from the recorded one, and
    `CodeNotReadError` when the code cannot be read.
    """
    checksum = code_checksum(source, module, package=hosted.package, version=hosted.version)
    with store.transaction(context) as tx:
        recorded = recorded_checksum(tx, hosted.package, hosted.version)
    if recorded != checksum:
        raise CodeDiffersError
