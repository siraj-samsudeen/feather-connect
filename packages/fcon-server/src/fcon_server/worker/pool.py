"""A worker's hosts: a pool of single-task hosts per package version (engine-workers, design decision 3).

A task takes a host of its version: an idle one, warm, when there is one, else a new one. A
host serves one task at a time, so a crash is always one task's. When the task ends, the host
goes back to its version's idle hosts, unless it is spent (it crashed, was killed or broke the
protocol): a spent host is never reused. The pool has at most `size` hosts, the worker's tasks
at once: to start one when it is full, it stops an idle host of another version. Idle hosts stop
with the worker.

A task's thread owns the host it took until it gives it back, whatever way its task ended: it
always gives it back, and the pool decides. A host is reused only when its last read ended on its
`done` or `error` answer; one given back mid-read (the task ended by an error of the worker's
own, such as a block that could not be written) would answer the old read's blocks to the next
task, so the pool kills it.

A version whose host fails to start (R2.18) is shown as failing and is not ready for work for a
pause that doubles at each failure in a row, from `FIRST_PAUSE_S` up to `LONGEST_PAUSE_S`; then
the next task of it starts a host again. A host of it that answers ends the failures.
"""

import logging
import threading
import time
from collections.abc import Callable, Mapping

from fcon_server.worker.heartbeats import Hosted, HostState
from fcon_server.worker.hosts import Host, HostedCode, start_host
from fcon_server.worker.protocol import NOT_STARTED

log = logging.getLogger("fcon.worker")

FIRST_PAUSE_S = 5.0  # after a version's host first fails to start; doubled at each failure in a row
LONGEST_PAUSE_S = 300.0


class HostPool:
    """The hosts of a worker's package versions, at most `size` of them; the task threads share it.

    `clock` is a steady clock in seconds (`time.monotonic`; a test's own).
    """

    def __init__(
        self, code_of: Mapping[Hosted, HostedCode], size: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._code_of = code_of
        self._size = size
        self._clock = clock
        self._idle: dict[Hosted, list[Host]] = {}
        self._busy: dict[Hosted, list[Host]] = {each: [] for each in code_of}
        self._answered: set[Hosted] = set()  # versions a host of which answered since their last failure
        self._failures: dict[Hosted, int] = {}  # failures to start in a row
        self._ready_at: dict[Hosted, float] = {}  # when a failing version's pause ends
        self._starting = 0  # hosts being started, outside the lock, counted in the pool's size
        self._lock = threading.Lock()

    def take(self, hosted: Hosted, names: str = "") -> Host:
        """A host of the version for one task: an idle one when there is one, else a new one.

        Starting a host is logged, naming the task by `names`: a restart once its version failed to start.
        """
        with self._lock:
            if self._idle.get(hosted):
                host = self._idle[hosted].pop()
                self._busy[hosted].append(host)
                return host
            to_stop = self._room_for_one()
            self._starting += 1
            failures = self._failures.get(hosted, 0)
        if to_stop is not None:
            log.info("host stopped: %s: an idle host of another version, to make room", names)
            to_stop.stop()
        if failures:
            log.info("host restarted: %s: after %d failures to start", names, failures)
        else:
            log.info("host started: %s", names)
        try:
            host = start_host(self._code_of[hosted])
        finally:
            with self._lock:
                self._starting -= 1
        with self._lock:
            self._busy[hosted].append(host)
        return host

    def _room_for_one(self) -> Host | None:
        """An idle host taken out to make room for a new one when the pool is full; None when there is room.

        A full pool has an idle host: no more tasks than `size` run at once, each on one host.
        """
        busy_count = self._starting + sum(len(busy) for busy in self._busy.values())
        idle_count = sum(len(idle) for idle in self._idle.values())
        if busy_count + 1 + idle_count <= self._size:
            return None
        return next(idle.pop() for idle in self._idle.values() if idle)

    def give_back(self, hosted: Hosted, host: Host) -> None:
        """Takes the host back once its task has ended: idle for the next task of its version, else killed.

        Killed when it is spent, or still mid-read.

        A host that answered ends its version's failures; one that failed to start adds one, and
        its version's pause.
        """
        with self._lock:
            self._busy[hosted].remove(host)
            if host.has_answered:
                self._answered.add(hosted)
                self._failures.pop(hosted, None)
            elif host.exit_code() == NOT_STARTED:
                self._answered.discard(hosted)
                failures = self._failures[hosted] = self._failures.get(hosted, 0) + 1
                self._ready_at[hosted] = self._clock() + min(FIRST_PAUSE_S * 2 ** (failures - 1), LONGEST_PAUSE_S)
            if not (host.is_spent or host.is_mid_read):
                self._idle.setdefault(hosted, []).append(host)
                return
        host.kill()
        host.close()

    def states(self) -> dict[Hosted, HostState]:
        """Each version's state for the heartbeat: failing, starting while its first host is yet to answer, or running."""
        with self._lock:
            return {each: self._state(each) for each in self._code_of}

    def _state(self, hosted: Hosted) -> HostState:
        """The version's state; the lock is held."""
        if hosted in self._answered or any(host.has_answered for host in self._busy[hosted]):
            return "running"
        if hosted in self._failures:
            return "failing"
        return "starting" if self._busy[hosted] else "running"

    def ready(self) -> tuple[Hosted, ...]:
        """The versions ready for work: all but those failing to start, until their pause ends."""
        now = self._clock()
        with self._lock:
            return tuple(each for each in self._code_of if self._ready_at.get(each, now) <= now)

    def stop_all(self) -> None:
        """Stops every idle host, as the worker stops."""
        with self._lock:
            hosts = [host for idle in self._idle.values() for host in idle]
            self._idle.clear()
        for host in hosts:
            host.stop()
