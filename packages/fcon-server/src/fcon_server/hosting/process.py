"""A package host process: started with nothing of the server's, its output read through the secret stripper, its end classed.

`host_environment` keeps only an allowlist of the parent's variables, never an `FCON_*` one, so
package code finds no database address and no server secret (R2.17, convention 16). The host's
standard error (anything the package prints, and its own warnings) is read on a thread of its
own and logged line by line, each line masked of every secret the host has been handed.
`crash_of` classes a host that ended without saying why (host-boundary decision 7).
"""

import contextlib
import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import IO, Literal

from fcon_sdk.boundary.host import OUT_OF_MEMORY_EXIT
from fcon_sdk.boundary.secrets import Redactor

type StopReason = Literal["lease_lost", "worker_stopping", "time_limit", "protocol"]
type CrashKind = Literal["out_of_memory", "time_limit", "signal", "exited", "stopped"]

_log = logging.getLogger("fcon.hosting")
# What a Python process needs to start and find its files; nothing that holds a secret or an address.
_KEPT = frozenset({"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "HOME"})
_LONGEST_LINE = 4_096  # characters of one line of the host's output that are logged
_NEWLINE = b"\n"
LOGGED_LINES = 10_000  # lines of a host's output that are logged; the rest are dropped, saying so once (#76)
OUTPUT_WAIT_S = 5.0  # how long closing a host waits for its output to end; a child of the package may hold it open


def host_environment(parent: Mapping[str, str], package_paths: Sequence[str]) -> dict[str, str]:
    """The host's environment: the allowlisted variables of `parent`, and `PYTHONPATH` naming the package's folders.

    A `COVERAGE_…` variable is kept too, so a test run measures the host; it holds no secret.
    """
    kept = {name: value for name, value in parent.items() if name.upper() in _KEPT or name.startswith("COVERAGE_")}
    return kept | {"PYTHONPATH": os.pathsep.join(package_paths)}


@dataclass(frozen=True)
class Crash:
    """How a host ended without saying how its task ended, and whether its task caused it (#42 point 8)."""

    kind: CrashKind
    caused_by_task: bool
    exit_status: int | None = None


def crash_of(exit_status: int, stopped_for: StopReason | None) -> Crash:
    """Classes a host's end: stopped by the supervisor (not the task's doing), or a crash the task caused.

    The time limit is the task's doing; a lost lease or a stopping worker is not. Otherwise a
    negative status is a signal (POSIX), the host's own out-of-memory status says so, and any
    other is an exit.
    """
    if stopped_for in ("lease_lost", "worker_stopping"):
        return Crash("stopped", caused_by_task=False, exit_status=exit_status)
    if stopped_for == "time_limit":
        return Crash("time_limit", caused_by_task=True, exit_status=exit_status)
    if exit_status == OUT_OF_MEMORY_EXIT:
        return Crash("out_of_memory", caused_by_task=True, exit_status=exit_status)
    return Crash("signal" if exit_status < 0 else "exited", caused_by_task=True, exit_status=exit_status)


class HostProcess:
    """A running host: its frames' streams, its output logged masked, and how it was stopped, when it was."""

    def __init__(self, process: subprocess.Popen[bytes], folder: tempfile.TemporaryDirectory[str]) -> None:
        self._process = process
        self._folder = folder
        self.stopped_for: StopReason | None = None
        # Every secret the host was ever handed: its output is read on a thread of its own, so a line
        # printed during one task may be logged after it ended (found by the masking test).
        self.redactor = Redactor()
        self.lines_logged = 0  # of its output, since its current task began: its caller resets it per task
        assert process.stdin is not None and process.stdout is not None and process.stderr is not None  # noqa: S101  # started with pipes
        self.outgoing: IO[bytes] = process.stdin
        self.incoming: IO[bytes] = process.stdout
        self._output = threading.Thread(target=self._log_output, args=(process.stderr,), daemon=True)
        self._output.start()

    def _log_output(self, stream: IO[bytes]) -> None:
        """Logs each line the host writes to its standard error, masked, then cut at `_LONGEST_LINE` characters.

        A line is read at most twice that long, so a secret that starts in the logged part is
        masked whole (a secret is shorter than a line); the rest of a longer line is skipped, so a
        host can't fill the supervisor's memory with one endless line.
        """
        with stream:  # closed here, once the output ends, so `close` need not wait for a child holding it
            self._log_lines(stream)

    def _log_lines(self, stream: IO[bytes]) -> None:
        """Logs the lines of the host's standard error until it ends (`_log_output`); past `LOGGED_LINES` in a task, reads and drops them."""
        while line := stream.readline(2 * _LONGEST_LINE):
            if not line.endswith(_NEWLINE):
                while (rest := stream.readline(_LONGEST_LINE)) and not rest.endswith(_NEWLINE):
                    pass
            self.lines_logged += 1
            if self.lines_logged > LOGGED_LINES:
                if self.lines_logged == LOGGED_LINES + 1:
                    _log.warning(
                        "package host %d wrote more than %d lines; the rest are dropped",
                        self._process.pid,
                        LOGGED_LINES,
                    )
                continue
            text = self.redactor.text(line.decode(errors="replace")).rstrip()[:_LONGEST_LINE]
            _log.warning("package host %d said: %s", self._process.pid, text)

    def stop(self, why: StopReason) -> None:
        """Kills the host and remembers why, so its end is classed as the supervisor's doing or the task's.

        The first reason stands: a second stop (a lost lease racing the time limit) changes nothing.
        """
        if self.stopped_for is None:
            self.stopped_for = why
        self._kill()

    def _kill(self) -> None:
        """Kills the host and, where there are process groups, every process it started; waits for the host."""
        if sys.platform != "win32":  # pragma: no branch  # one side runs on each platform
            with contextlib.suppress(ProcessLookupError):  # a host that has ended has no group left
                os.killpg(self._process.pid, signal.SIGKILL)  # its own session (`start_host`)
        self._process.kill()
        self._process.wait()

    def is_running(self) -> bool:
        """Whether the host's process is still running."""
        return self._process.poll() is None

    def ended(self, timeout_s: float = 10.0) -> Crash:
        """Waits for the host to end, then classes its end.

        A host still running after `timeout_s` is killed: it has stopped talking, so its end is
        the task's doing.
        """
        try:
            exit_status = self._process.wait(timeout_s)
        except subprocess.TimeoutExpired:  # it said it crashed, or closed its output, yet runs on
            self._kill()
            exit_status = self._process.wait()
        self._output.join(timeout_s)
        return crash_of(exit_status, self.stopped_for)

    def close(self) -> None:
        """Closes the host's input, so a host between tasks ends, waits for it, and closes its other streams."""
        try:
            self.outgoing.close()
        except OSError:  # a frame the host never read is left over: it has gone
            pass
        try:
            self._process.wait(OUTPUT_WAIT_S)
        except subprocess.TimeoutExpired:  # a package that ignores its input ending would hold the pool
            self._kill()
        self._output.join(OUTPUT_WAIT_S)
        self.incoming.close()
        self._folder.cleanup()


def start_host(package_paths: Sequence[str], parent: Mapping[str, str] | None = None) -> HostProcess:
    """Starts a package host (`python -m fcon_sdk.boundary`) on the worker's own Python, in an empty folder of its own.

    The environment is the only isolation this gives: the host runs as the worker's own user, so
    keeping it from the worker's files and processes needs a user or container of its own, which
    the deployment provides (#45).
    """
    folder = tempfile.TemporaryDirectory(
        prefix="fcon-host-", ignore_cleanup_errors=True
    )  # removed by `close`, once the host has ended
    process = subprocess.Popen(  # this Python, a fixed module: no input from a package or a person
        [sys.executable, "-m", "fcon_sdk.boundary"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=host_environment(os.environ if parent is None else parent, [os.path.abspath(p) for p in package_paths]),
        cwd=folder.name,  # an empty folder, not the worker's, whose .env holds the server's secrets in development
        # A process group (Windows) or session (elsewhere) of its own: a stop signal sent to the
        # worker's group reaches the worker alone, which lets the current read end (engine-workers).
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
        start_new_session=sys.platform != "win32",
    )
    return HostProcess(process, folder)
