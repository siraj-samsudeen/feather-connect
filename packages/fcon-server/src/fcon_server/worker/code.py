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
from fcon_server.worker.environment import host_environment

READ_DEFINITIONS_WITHIN_S = 60  # importing a package's code, as a host starting does


def code_checksum(source: Path, module: str, *, package: str, version: str) -> str:
    """The checksum of the definitions the package's code in `source` declares, as `package` at `version`."""
    environment = host_environment(os.environ, source, is_windows=sys.platform == "win32")
    done = subprocess.run(  # noqa: S603 - this Python, our own module, the package's names as arguments
        [sys.executable, "-m", "fcon_server.worker.describe", module, package, version],
        cwd=source,
        env=environment,
        capture_output=True,
        timeout=READ_DEFINITIONS_WITHIN_S,
        check=True,
    )
    return parse_definitions(done.stdout).checksum
