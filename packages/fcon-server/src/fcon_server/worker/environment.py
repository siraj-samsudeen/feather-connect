"""The environment a package host starts with: an allow-list, never the worker's own (ADR 0031).

The supervisor starts each host with what `host_environment` gives (engine-workers, design
decision 2): what the operating system needs to start Python, and the package folder on the
import path. Nothing else crosses, so a setting added to the worker later never leaks to package
code: no `FCON_*` setting, no database address, no secret key.
"""

from collections.abc import Mapping
from pathlib import Path

ALLOWED_ON_WINDOWS = ("PATH", "SYSTEMROOT", "TEMP", "TMP")  # Python needs SYSTEMROOT to start, TEMP for files
ALLOWED_ELSEWHERE = ("PATH", "HOME", "LANG")  # LANG: the locale, so text is read as UTF-8


def host_environment(
    worker_environment: Mapping[str, str], package_folder: Path, *, is_windows: bool
) -> dict[str, str]:
    """The variables a host for the package in `package_folder` starts with.

    Only the allowed names the worker's own environment has are copied from it (the caller passes
    `os.environ`), and `PYTHONPATH` is the package folder, whatever the worker's was.
    """
    allowed = ALLOWED_ON_WINDOWS if is_windows else ALLOWED_ELSEWHERE
    environment = {name: worker_environment[name] for name in allowed if name in worker_environment}
    environment["PYTHONPATH"] = str(package_folder)
    return environment
