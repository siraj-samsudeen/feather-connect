"""A worker's hosts: a pool of single-task hosts per package version (engine-workers, design decision 3).

A task takes a host of its version: an idle one, warm, when there is one, else a new one. A
host serves one task at a time, so a crash is always one task's. When the task ends, the host
goes back to its version's idle hosts, unless it is spent (it crashed, was killed or broke the
protocol): a spent host is never reused. A host never serves two tenants (#53's rule): hosts are
kept by tenant and version, so a secret one tenant's task handed a host never reaches another's.
The pool has at most `size` hosts, the worker's tasks at once: to start one when it is full, it
stops an idle host of another tenant or version. Idle hosts stop with the worker.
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
        self._idle: dict[tuple[str, Hosted], list[Host]] = {}
        self._busy = 0
        self._lock = threading.Lock()

    def code(self, hosted: Hosted) -> HostedCode:
        """Where the hosted version's code is."""
        return self._code_of[hosted]

    def take(self, tenant_id: str, hosted: Hosted) -> Host:
        """A host of the version for one task of the tenant: an idle one of theirs when there is one, else a new one."""
        ended: list[Host] = []
        with self._lock:
            self._busy += 1
            idle = self._idle.get((tenant_id, hosted), [])
            while idle:
                host = idle.pop()
                if host.process.is_running():
                    return host
                ended.append(host)  # it died between tasks: no task's crash
            to_stop = self._room_for_one()
        try:
            for each in ended if to_stop is None else [*ended, to_stop]:
                each.close()
            return start_host(self._code_of[hosted])
        except BaseException:
            with self._lock:
                self._busy -= 1
            raise

    def _room_for_one(self) -> Host | None:
        """An idle host taken out to make room for a new one when the pool is full; None when there is room.

        A full pool has an idle host: no more tasks than `size` run at once, each on one host.
        """
        idle_count = sum(len(idle) for idle in self._idle.values())
        if self._busy + idle_count <= self._size:
            return None
        return next((idle.pop() for idle in self._idle.values() if idle), None)

    def give_back(self, tenant_id: str, hosted: Hosted, host: Host) -> None:
        """Takes the host back once its task has ended: idle for the tenant's next task of its version, or ended if spent."""
        with self._lock:
            self._busy -= 1
            if not host.is_spent:
                self._idle.setdefault((tenant_id, hosted), []).append(host)
                return
        host.close()

    def stop_all(self) -> None:
        """Stops every idle host, as the worker stops."""
        with self._lock:
            hosts = [host for idle in self._idle.values() for host in idle]
            self._idle.clear()
        for host in hosts:
            host.close()
