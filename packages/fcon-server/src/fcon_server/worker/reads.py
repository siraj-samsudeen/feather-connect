"""A read task's effect, run by a worker (running-work, "Running a read"; design decision 7).

The task names its partition: a slice of a dataset, the whole dataset being its one partition.
From it come the dataset's definition at the task's package version and the slice's values. A
`Full()` read is a complete read of the slice; any other a changes-only read from the slice's
position. The host reads the source; each block it answers is written by `Read.add_block` in a
transaction fenced by the task's token, so a worker that lost its claim writes nothing. At `done`
the read's counts go on the task in the transaction that finishes it; at `error` the read is
cleaned up, then the task tried again or failed, as the connector classed the error.
"""

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, cast
from uuid import UUID

from fcon_sdk.core.partitions import Field, Scheme, Values
from fcon_sdk.values import JsonValue
from fcon_server.data.reading import BLOCK_SIZE, Read, start_read
from fcon_server.data.versions import Dataset, ReadInProgressError
from fcon_server.engine.attempts import (
    LastingError,
    PassingError,
    end_crashed,
    fail,
    finish_cancelled,
    finish_read,
    retry,
)
from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.errors import LeaseLostError
from fcon_server.engine.leases import renew
from fcon_server.engine.settings import Settings
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store, Transaction
from fcon_server.worker import protocol
from fcon_server.worker.hosts import Host

log = logging.getLogger("fcon.worker")


@dataclass(frozen=True)
class _Crashed:
    """How a read ends whose host ended, or broke the protocol, before its answer."""


@dataclass(frozen=True)
class _OverTime:
    """How a read ends whose host was killed over the read's time limit; `moved`, whether it had read anything."""

    moved: bool


@dataclass(frozen=True)
class _Cancelled:
    """How a read ends whose cancel was asked for: after its current block, its host killed."""


@dataclass(frozen=True)
class _NotStarted:
    """How a read ends whose host failed to start: its package's code could not be loaded (R2.18)."""


type _Ending = protocol.Done | protocol.Error | _Crashed | _OverTime | _Cancelled | _NotStarted

OVER_TIME = "over its time limit"
NOT_STARTED = "its package failed to start"
COULD_NOT_RUN = "the worker could not run it"  # an unexpected error of the worker's own, tried again


@dataclass(frozen=True)
class _Partition:
    """The task's partition, with its dataset's catalog entry and definition at the task's version."""

    dataset_id: UUID
    dataset_name: str
    package: str
    values: dict[str, JsonValue]
    position: JsonValue
    definition: dict[str, object]
    package_version_id: UUID


_PARTITION = """
    SELECT dataset.id AS dataset_id, dataset.name AS dataset_name, dataset.package, partition."values",
        partition.position, definition.definition, version.id AS package_version_id
    FROM fcon.partition AS partition
    JOIN fcon.catalog_entry AS dataset
        ON dataset.tenant_id = partition.tenant_id AND dataset.id = partition.dataset_id
    JOIN fcon.package_version AS version
        ON version.tenant_id = dataset.tenant_id AND version.package = dataset.package AND version.version = %(version)s
    JOIN fcon.catalog_definition AS definition
        ON definition.tenant_id = version.tenant_id AND definition.package_version_id = version.id
            AND definition.entry_id = dataset.id
    WHERE partition.tenant_id = %(tenant_id)s AND dataset.tenant_id = %(tenant_id)s
        AND version.tenant_id = %(tenant_id)s AND definition.tenant_id = %(tenant_id)s
        AND partition.id = %(partition_id)s
"""


@dataclass(frozen=True)
class _Package:
    """The package a task's flow is in."""

    package: str


_FLOW_PACKAGE = "SELECT package FROM fcon.catalog_entry WHERE tenant_id = %(tenant_id)s AND id = %(flow_id)s"


def package_of(store: Store, context: Context, claimed: ClaimedTask) -> str:
    """The package of the claimed task's flow, whose code at the task's version runs it."""
    with store.transaction(context) as tx:
        found = tx.fetch_one(_Package, _FLOW_PACKAGE, {"flow_id": claimed.flow_id})
    assert found is not None  # noqa: S101 - a task's flow is in its tenant's catalog (a foreign key)
    return found.package


def _dataset(partition: _Partition) -> Dataset:
    """What the read needs to know of the dataset, from its definition."""
    definition = partition.definition
    shape = cast(dict[str, object] | None, definition["shape"])
    # Any: each a Field's own attributes, as the catalog wrote them
    fields = cast(list[dict[str, Any]], definition["partition"])
    return Dataset(
        id=partition.dataset_id,
        key_field=str(definition["key"]),
        scheme=Scheme(tuple(Field(**each) for each in fields), str(definition["time_zone"])),
        shape=None if shape is None else tuple(shape),
        allows_empty=bool(definition["allow_empty"]),
        package_version_id=partition.package_version_id,
    )


def _is_complete(partition: _Partition) -> bool:
    """Whether the dataset's change is found by reading it whole (`Full()`), so its read is complete."""
    change = cast(dict[str, object] | None, partition.definition["change"])
    return change is not None and change["kind"] == "full"


@dataclass(frozen=True)
class RunningTask:
    """A claimed task as its thread runs it: its claim, the engine's settings, and why its host was killed, if it was.

    `given_up` is set when its renewal gave it up (its lease lost), `over_time` when it ran past
    its kind's time limit; either is set before the host is killed. `cancel_asked` is set when a
    renewal gives back the task's cancel flag. `names` is what its log lines name it by: its
    tenant, worker, task, run and package version (never its claim token).
    """

    claimed: ClaimedTask
    settings: Settings
    given_up: threading.Event = field(default_factory=threading.Event)
    over_time: threading.Event = field(default_factory=threading.Event)
    cancel_asked: threading.Event = field(default_factory=threading.Event)
    names: str = ""

    def fence(self, tx: Transaction) -> None:
        """Renews the task's lease with its token inside a block's transaction: a lost claim rolls the block back."""
        if renew(tx, self.claimed, self.settings):
            self.cancel_asked.set()


def _answers_into(read: Read, host: Host, task: RunningTask) -> protocol.Done | protocol.Error | _Cancelled:
    """Writes each block the host answers into the read, and logs its log lines, until its `done` or `error`.

    After a block, a cancel asked for ends the read: its host is killed, being part way through.
    """
    while True:
        answer = host.receive()
        if isinstance(answer, protocol.Block):
            read.add_block(answer.records, answer.cursor, answer.position, fence=task.fence)
            if task.cancel_asked.is_set():
                log.info("host killed: %s: the task's cancel was asked for, ending it after this block", task.names)
                host.kill()
                return _Cancelled()
        elif isinstance(answer, protocol.Log):
            log.info("package log: %s: %s", task.names, answer.message)
        elif isinstance(answer, protocol.Done | protocol.Error):
            return answer
        else:
            raise protocol.ProtocolError(f"a host does not answer {protocol.encode_message(answer).decode().strip()}")


def _partition_of(store: Store, context: Context, claimed: ClaimedTask) -> _Partition:
    """The claimed task's partition, with its dataset's entry and definition at the task's version."""
    params = {"partition_id": claimed.partition_id, "version": claimed.package_version}
    with store.transaction(context) as tx:
        partition = tx.fetch_one(_Partition, _PARTITION, params)
    assert partition is not None  # noqa: S101 - a read task's partition and version are in its tenant's catalog
    return partition


def _answer(read: Read, host: Host, task: RunningTask) -> _Ending | None:
    """The host's last answer to the read, its blocks written; a crash's passing error; None when the task was given up."""
    try:
        return _answers_into(read, host, task)
    except (EOFError, protocol.ProtocolError) as err:
        if task.given_up.is_set():
            return None
        if task.over_time.is_set():
            return _OverTime(moved=read.counts().records_read > 0)
        if host.has_not_started():
            log.warning("host failed to start: %s: its package's code could not be loaded", task.names)
            return _NotStarted()
        log.warning("host crashed: %s: %s", task.names, err or "it ended")
        return _Crashed()


def _end(store: Store, context: Context, task: RunningTask, read: Read | None, ending: _Ending) -> None:
    """Ends the task as the read ended: done with its counts; else its read cleaned up, then tried again or failed.

    Logs the task's new state: done, queued (to be tried again), failed or cancelled.
    """
    if read is not None and not isinstance(ending, protocol.Done):
        read.clean_up()
    with store.transaction(context) as tx:
        match ending:
            case protocol.Done():
                assert read is not None  # noqa: S101 - only a read that was started is done
                finish_read(tx, task.claimed, read.counts())
                state = "done"
            case _Crashed():
                state = end_crashed(tx, task.claimed, task.settings)
            case _Cancelled():
                finish_cancelled(tx, task.claimed)
                state = "cancelled"
            case _NotStarted():  # never ran: no try spent, no crash counted
                state = retry(tx, task.claimed, task.settings, PassingError(NOT_STARTED, spends_try=False))
            case _OverTime(moved=moved):
                state = retry(tx, task.claimed, task.settings, PassingError(OVER_TIME, spends_try=not moved))
            case protocol.Error(error_class="passing"):
                state = retry(tx, task.claimed, task.settings, PassingError(ending.message))
            case _:  # a lasting error
                fail(tx, task.claimed, LastingError(ending.message))
                state = "failed"
    log.info("task ended %s: %s", state, task.names)


def run_read(store: Store, context: Context, task: RunningTask, host: Host) -> None:
    """Runs the claimed read task with the host, in the task's tenant (`context`), and ends it.

    A slice with a read open already is tried again later, as a passing error. A host that ends,
    or answers a line that is not a message, before its `done` or `error` has crashed: the read is
    cleaned up and the crash counted on the task (`end_crashed`). A host killed over the time
    limit (`over_time`) is tried again; a read that was still reading spends no try. A host that
    failed to start (its package not loaded) is tried again, spending no try. A host killed
    because the task was `given_up` (its lease lost, `renewal.py`) writes nothing more. A cancel
    asked for ends the task cancelled after the current block, its read cleaned up. A record the
    read can't store (without its key, say) fails the task, a lasting error of the package's data;
    any other error once the read started is a passing one; either way the read is cleaned up.
    Raises `LeaseLostError` when a block finds the task's claim lost: that block is not written.
    """
    partition = _partition_of(store, context, task.claimed)
    complete = _is_complete(partition)
    try:
        read = start_read(store, context, _dataset(partition), [cast(Values, partition.values)] if complete else None)
    except ReadInProgressError as err:  # another read of the slice is open: its seal or clean-up ends it
        _end(store, context, task, None, protocol.Error("passing", str(err)))
        return
    local_name = partition.dataset_name.removeprefix(f"{partition.package}.")
    try:
        host.send(protocol.Read(local_name, partition.values, None if complete else partition.position, BLOCK_SIZE))
        answer = _answer(read, host, task)
    except LeaseLostError:
        raise
    except ValueError as err:  # the package's records: one without its key or a slice's field, a reserved name
        answer = protocol.Error("lasting", str(err))
    except Exception as err:  # noqa: BLE001 - whatever else goes wrong, the read is cleaned up and the attempt ended
        answer = protocol.Error("passing", f"{COULD_NOT_RUN}: {err}")
    if answer is not None:
        _end(store, context, task, read, answer)
