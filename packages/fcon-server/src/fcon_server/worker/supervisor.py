"""The worker's supervisor (engine-workers, design decision 3; ADR 0031): `fcon worker` runs it until told to stop.

It adds the worker's row and starts the heartbeat on a thread of its own. Until the stop event a
stop signal sets, its main thread claims the read tasks of the package versions it hosts (design
decision 5), across tenants, while it runs fewer than its tasks at once, and runs each on a
thread of its own: a host of the task's version taken from the worker's pool (`pool.py`), its
lease renewed (`renewal.py`), its read written (`reads.py`). Once stopped, it lets the tasks it
is running end, stops its hosts, and marks its row stopped.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from importlib.metadata import version
from uuid import UUID

from fcon_server.engine.attempts import PassingError, retry
from fcon_server.engine.claims import ClaimedTask, claim
from fcon_server.engine.errors import LeaseLostError
from fcon_server.engine.settings import Settings, default_settings
from fcon_server.store.context import Context
from fcon_server.store.errors import StoreError
from fcon_server.store.transaction import Store
from fcon_server.worker.heartbeats import Hosted, beat, start_worker, stop_worker
from fcon_server.worker.hosts import Host, HostedCode
from fcon_server.worker.pool import HostPool
from fcon_server.worker.reads import COULD_NOT_RUN, RunningTask, package_of, run_read
from fcon_server.worker.renewal import Renewal

log = logging.getLogger("fcon.worker")

CODE_VERSION = version("fcon-server")  # the product's code a worker runs, shown in the list of workers
READ_TIME_LIMIT_S = 3600.0  # an operator's setting, FCON_WORKER_READ_TIME_LIMIT (design decision 3)
TASKS_AT_ONCE = 4  # an operator's setting, FCON_WORKER_TASKS (design decision 3)
BEAT_EVERY_S = 10.0  # a heartbeat's period (#42 round 3): three missed, and the worker is shown as gone
# On Windows a wait with no timeout keeps the main thread from running a signal handler, so the
# stop signal's handler, which sets `stop`, would never run: the main thread waits in slices.
STOP_CHECK_S = 0.5


@dataclass(frozen=True)
class WorkerSettings:
    """How a worker runs: tasks at once, a read's time limit, its heartbeat's period, the engine's numbers (leases, tries)."""

    tasks_at_once: int = TASKS_AT_ONCE
    read_time_limit_s: float = READ_TIME_LIMIT_S
    beat_every_s: float = BEAT_EVERY_S
    engine: Settings = field(default_factory=default_settings)


@dataclass(frozen=True)
class _Worker:
    """What a worker's threads share: the store, the worker's context and id, its hosts and its settings.

    `names` is what each of its log lines names it by: its tenant and its id (engine-workers, task 3.8).
    """

    store: Store
    context: Context
    id: UUID
    hosts: HostPool
    settings: WorkerSettings

    @property
    def names(self) -> str:
        """The worker's tenant and id, as its log lines name it."""
        return f"tenant={self.context.tenant_id} worker={self.id}"


def _task_names(worker: _Worker, claimed: ClaimedTask, package: str) -> str:
    """What a task's log lines name it by: its tenant, worker, task, run and package version; never its claim token."""
    return (
        f"tenant={claimed.tenant_id} worker={worker.id} task={claimed.id} run={claimed.run_id}"
        f" package={package} version={claimed.package_version}"
    )


def _beat_until(worker: _Worker, stop: threading.Event) -> None:
    """Marks the worker as heard from, with its hosts' states, every beat until `stop` is set.

    The heartbeat thread's work. A beat that fails (the database out of reach) is logged and
    tried again at the next one, so a worker that is running is not shown as gone once the
    database is back.
    """
    every_s = worker.settings.beat_every_s
    while not stop.wait(every_s):
        try:
            beat(worker.store, worker.context, worker.id, worker.hosts.states())
        except StoreError as err:
            log.warning("a heartbeat failed, tried again in %.0f s: %s: %s", every_s, worker.names, err)


def _killer(host: Host, names: str, why: str, then: Callable[[], None]) -> Callable[[], None]:
    """What kills the task's host from another thread, saying why in the log, once `then` has noted it."""

    def kill() -> None:
        """Notes why (`then`), logs it, and kills the host."""
        then()
        log.warning("host killed: %s: %s", names, why)
        host.kill()

    return kill


def _run_task(worker: _Worker, claimed: ClaimedTask) -> None:
    """A task thread's work: runs the claimed read with a host of its version, and never lets the thread die silently.

    A lost lease gives the task up: nothing more is written, and the sweeper returns it. Any other
    error, before the read starts (its host can't be started, say) or outside it, is logged with
    the task's names and ends the attempt as a passing error, to be tried again; if even that
    fails (the database out of reach), the sweeper returns the task.
    """
    task_context = replace(worker.context, tenant_id=claimed.tenant_id)
    names = _task_names(worker, claimed, "?")
    try:
        hosted = Hosted(package_of(worker.store, task_context, claimed), claimed.package_version)
        names = _task_names(worker, claimed, hosted.package)
        _run_hosted(worker, task_context, claimed, hosted, names)
    except LeaseLostError as err:
        log.warning("task given up: %s: %s", names, err)
    except Exception as err:  # logged, and the attempt ended: a task thread never dies silently
        log.warning("task ended: %s: %s: %s", names, COULD_NOT_RUN, err, exc_info=True)
        try:
            with worker.store.transaction(task_context) as tx:
                retry(tx, claimed, worker.settings.engine, PassingError(f"{COULD_NOT_RUN}: {err}"))
        except StoreError as again:
            log.warning("task's attempt not ended: %s: %s; the sweeper returns it", names, again)


def _run_hosted(worker: _Worker, context: Context, claimed: ClaimedTask, hosted: Hosted, names: str) -> None:
    """Runs the claimed read with a host of its version from the pool, its lease renewed, in the task's `context`.

    A lost lease (a renewal or a block finding the claim someone else's) kills its host. Past the
    read's time limit its host is killed, and the read tried again. The host goes back to the pool
    however the task ended; the pool kills one left mid-read.
    """
    log.info("task claimed: %s, attempt %d", names, claimed.claim_count)
    host = worker.hosts.take(hosted, names)
    try:
        task = RunningTask(claimed, worker.settings.engine, names=names)
        lease_lost = _killer(host, names, "its lease is lost; the sweeper returns the task", lambda: None)
        renewal = Renewal(worker.store, context, task, lease_lost)
        timed_out = _killer(host, names, "the task timed out, over its time limit", task.over_time.set)
        time_limit = threading.Timer(worker.settings.read_time_limit_s, timed_out)
        renewal.start()
        time_limit.start()
        try:
            run_read(worker.store, context, task, host)
        finally:
            time_limit.cancel()
            renewal.finish()
    finally:
        worker.hosts.give_back(hosted, host)


def _claimed(worker: _Worker) -> ClaimedTask | None:
    """The next read task of a version ready for work, claimed; None when there is none, or the database is out of reach."""
    ready = worker.hosts.ready()
    if not ready:
        return None
    try:
        with worker.store.transaction(worker.context) as tx:
            hosted = [(each.package, each.version) for each in ready]
            return claim(tx, worker.settings.engine, hosted=hosted, kinds=["read"])
    except StoreError as err:
        log.warning("a claim failed, tried again in %.1f s: %s: %s", STOP_CHECK_S, worker.names, err)
        return None


def run_worker(
    store: Store,
    context: Context,
    code: tuple[HostedCode, ...],
    stop: threading.Event,
    settings: WorkerSettings = WorkerSettings(),  # frozen, so one shared default is safe
) -> None:
    """Runs a worker hosting the package versions whose `code` it is given until `stop` is set.

    Once stopped, its row says so, and the list of workers leaves it out.
    """
    hosted = tuple(each.hosted for each in code)
    worker_id = start_worker(store, context, CODE_VERSION, hosted)
    hosts = HostPool({each.hosted: each for each in code}, settings.tasks_at_once)
    worker = _Worker(store, context, worker_id, hosts, settings)
    log.info("worker started: %s, hosting %s", worker.names, ", ".join(f"{e.package} {e.version}" for e in hosted))
    heartbeat = threading.Thread(target=_beat_until, args=(worker, stop), name="fcon-heartbeat", daemon=True)
    heartbeat.start()
    running: list[threading.Thread] = []
    while not stop.is_set():
        running = [each for each in running if each.is_alive()]
        claimed = None if len(running) >= settings.tasks_at_once else _claimed(worker)
        if claimed is None:
            stop.wait(STOP_CHECK_S)
            continue
        task = threading.Thread(target=_run_task, args=(worker, claimed), name=f"fcon-task-{claimed.id}")
        task.start()
        running.append(task)
    log.info("worker stopping: %s, letting %d running tasks end", worker.names, len(running))
    for each in running:
        each.join()
    hosts.stop_all()
    heartbeat.join()
    stop_worker(store, context, worker_id)
    log.info("worker stopped: %s", worker.names)
