"""The environment a package host starts with: an allow-list, never the worker's own (ADR 0031).

The supervisor starts each host with what `host_environment` gives (engine-workers, design
decision 2): what the operating system needs to start Python, and the package folder on the
import path. Nothing else crosses, so a setting added to the worker later never leaks to package
code: no `FCON_*` setting, no database address, no secret key.
"""

from collections.abc import Mapping
from pathlib import Path

ALLOWED_ON_WINDOWS = ("PATH", "SYSTEMROOT", "TEMP", "TMP")  # Python needs SYSTEMROOT to start, TEMP for files


def host_environment(worker: Mapping[str, str], package_folder: Path, *, is_windows: bool) -> dict[str, str]:
    """The variables a host for the package in `package_folder` starts with, taken from the worker's `worker`."""
    environment = {name: worker[name] for name in ALLOWED_ON_WINDOWS}
    environment["PYTHONPATH"] = str(package_folder)
    return environment
