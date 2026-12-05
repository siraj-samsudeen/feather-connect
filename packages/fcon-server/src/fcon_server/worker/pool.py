"""A worker's hosts: a pool of single-task hosts per package version (engine-workers, design decision 3).

A task takes a host of its version: an idle one, warm, when there is one, else a new one. A
host serves one task at a time, so a crash is always one task's. When the task ends, the host
goes back to its version's idle hosts.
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
        self._lock = threading.Lock()

    def take(self, hosted: Hosted) -> Host:
        """A host of the version for one task: an idle one when there is one, else a new one."""
        with self._lock:
            idle = self._idle.get(hosted, [])
            if idle:
                return idle.pop()
        return start_host(self._code_of[hosted])

    def give_back(self, hosted: Hosted, host: Host) -> None:
        """Takes the host back once its task has ended, idle for the next task of its version."""
        with self._lock:
            self._idle.setdefault(hosted, []).append(host)

    def stop_all(self) -> None:
        """Stops every idle host, as the worker stops."""
        with self._lock:
            hosts = [host for idle in self._idle.values() for host in idle]
            self._idle.clear()
        for host in hosts:
            host.stop()
