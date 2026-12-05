"""A worker's hosts: a pool of single-task hosts per package version (engine-workers, design decision 3).

A task takes a host of its version: an idle one, warm, when there is one, else a new one. A
host serves one task at a time, so a crash is always one task's. When the task ends, the host
goes back to its version's idle hosts, unless it is spent (it crashed, was killed or broke the
protocol): a spent host is never reused. The pool has at most `size` hosts, the worker's tasks
at once: to start one when it is full, it stops an idle host of another version. Idle hosts stop
with the worker.
"""

import threading
from collections.abc import Mapping

from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.hosts import Host, HostedCode, start_host


class HostPool:
    """The hosts of a worker's package versions, at most `size` of them; the task threads share it."""

    def __init__(self, code_of: Mapping[Hosted, HostedCode], size: int) -> None:
        self._code_of = code_of
        self._size = size
        self._idle: dict[Hosted, list[Host]] = {}
        self._busy = 0
        self._lock = threading.Lock()

    def take(self, hosted: Hosted) -> Host:
        """A host of the version for one task: an idle one when there is one, else a new one."""
        with self._lock:
            self._busy += 1
            if self._idle.get(hosted):
                return self._idle[hosted].pop()
            to_stop = self._room_for_one()
        if to_stop is not None:
            to_stop.stop()
        return start_host(self._code_of[hosted])

    def _room_for_one(self) -> Host | None:
        """An idle host taken out to make room for a new one when the pool is full; None when there is room.

        A full pool has an idle host: no more tasks than `size` run at once, each on one host.
        """
        idle_count = sum(len(idle) for idle in self._idle.values())
        if self._busy + idle_count <= self._size:
            return None
        return next(idle.pop() for idle in self._idle.values() if idle)

    def give_back(self, hosted: Hosted, host: Host) -> None:
        """Takes the host back once its task has ended: idle for the next task of its version, or ended if spent."""
        with self._lock:
            self._busy -= 1
            if not host.is_spent:
                self._idle.setdefault(hosted, []).append(host)
                return
        host.kill()
        host.close()

    def stop_all(self) -> None:
        """Stops every idle host, as the worker stops."""
        with self._lock:
            hosts = [host for idle in self._idle.values() for host in idle]
            self._idle.clear()
        for host in hosts:
            host.stop()
