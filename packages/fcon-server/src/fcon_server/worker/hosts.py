"""Starting a package host and talking to it: the supervisor's side of the host protocol (ADR 0031).

A host is `python -m fcon_server.worker.host <module>` with a host's environment, the package's
`src` folder on its path, in a process group (Windows) or session (elsewhere) of its own, so a
stop signal sent to the worker's whole group reaches the worker alone and the current read can
finish. Its standard error goes to the worker's log a line at a time.
"""

import logging
import os
import subprocess
import sys
import threading
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from fcon_server.worker.environment import host_environment
from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.protocol import (
    LONGEST_LINE,
    NOT_STARTED,
    Done,
    Error,
    Message,
    ProtocolError,
    Read,
    Stop,
    decode_message,
    encode_message,
    log_line_from_stderr,
)

log = logging.getLogger("fcon.worker")

LEAVE_WITHIN_S = 10  # how long a host asked to stop has before it is killed


@dataclass(frozen=True)
class HostedCode:
    """A package version the worker hosts, and where its code is: its `src` folder and its module's name."""

    hosted: Hosted
    source: Path
    module: str


class Host:
    """A running package host: send it `read` and `stop`, receive its answers, stop or kill it.

    `kill` may come from another thread than the one receiving, which then gets `EOFError`; that
    thread closes the host's pipes with `close` (or `stop`) once it is done with it.
    """

    def __init__(self, process: subprocess.Popen[bytes], stdin: IO[bytes], stdout: IO[bytes]) -> None:
        self._process = process
        self._stdin = stdin
        self._stdout = stdout
        self.is_spent = False  # killed, ended, or broke the protocol: never given another task
        self.has_answered = False  # it gave an answer: it started
        self.is_mid_read = False  # sent a `read` whose last answer (`done` or `error`) has not come yet

    def send(self, message: Message) -> None:
        """Writes the message to the host's standard input; to a host that has ended, nothing: its answers end."""
        self.is_mid_read = isinstance(message, Read)
        try:
            self._stdin.write(encode_message(message))
            self._stdin.flush()
        except OSError:
            self.is_spent = True

    def receive(self) -> Message:
        """The host's next answer; `ProtocolError` for a line that is not one, `EOFError` when the host has ended."""
        line = self._stdout.readline(LONGEST_LINE + 1)
        if not line:
            self.is_spent = True
            raise EOFError
        try:
            answer = decode_message(line)
        except ProtocolError:
            self.is_spent = True
            raise
        self.has_answered = True
        if isinstance(answer, Done | Error):
            self.is_mid_read = False
        return answer

    def stop(self) -> None:
        """Asks the host to leave and waits for it; kills it if it does not leave in time."""
        try:
            self.send(Stop())
            self._stdin.close()
            self._process.wait(LEAVE_WITHIN_S)
        except OSError, subprocess.TimeoutExpired:
            self.kill()
        self.close()

    def kill(self) -> None:
        """Ends the host at once, whatever it is doing, with every process its package started.

        A child process package code started may hold the host's answers open; killing the host's
        whole process group (its tree, on Windows) lets the task's thread see their end.
        """
        self.is_spent = True
        command = kill_group_command(self._process.pid, is_windows=sys.platform == "win32")
        subprocess.run(command, capture_output=True, check=False)  # noqa: S603 - the system's own command, a number
        self._process.kill()  # in case the group's kill came too late or failed
        self._process.wait()

    def close(self) -> None:
        """Closes the pipes to and from the host, once it has ended."""
        with suppress(OSError):  # a host that ended early leaves what was last sent to it unflushed
            self._stdin.close()
        self._stdout.close()

    def has_not_started(self) -> bool:
        """Whether the host, once its answers have ended, ended because its package's code could not be loaded."""
        try:
            return self._process.wait(LEAVE_WITHIN_S) == NOT_STARTED
        except subprocess.TimeoutExpired:
            return False

    def exit_code(self) -> int | None:
        """The host's exit code once it has ended, else None."""
        return self._process.poll()


def kill_group_command(pid: int, *, is_windows: bool) -> list[str]:
    """The command that kills at once the host `pid` and every process under it.

    A host leads a process group of its own (a session, elsewhere than Windows), so its pid is its
    group's id; on Windows its process tree is killed.
    """
    if is_windows:
        return ["taskkill", "/F", "/T", "/PID", str(pid)]
    return ["kill", "-KILL", f"-{pid}"]


def _log_lines(stream: IO[bytes], code: HostedCode) -> None:
    """Passes each line the host writes to its standard error to the worker's log, until it ends."""
    with stream:
        for raw in stream:
            log.info("host %s %s: %s", code.hosted.package, code.hosted.version, log_line_from_stderr(raw))


def start_host(code: HostedCode) -> Host:
    """Starts a host of the package version, in a process group of its own, its standard error logged."""
    is_windows = sys.platform == "win32"
    process = subprocess.Popen(  # noqa: S603 - this Python, our own module, the package's module as argument
        [sys.executable, "-m", "fcon_server.worker.host", code.module],
        cwd=code.source,
        env=host_environment(os.environ, code.source, is_windows=is_windows),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if is_windows else 0,
        start_new_session=not is_windows,
    )
    assert process.stdin is not None and process.stdout is not None and process.stderr is not None  # noqa: S101 - piped above
    threading.Thread(target=_log_lines, args=(process.stderr, code), name="fcon-host-log", daemon=True).start()
    return Host(process, process.stdin, process.stdout)
