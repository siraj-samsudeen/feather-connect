"""A read task's effect, run by a worker (running-work, "Running a read"; design decision 7).

The task names its partition: a slice of a dataset, the whole dataset being its one partition.
From it come the dataset's definition at the task's package version and the slice's values. A
`Full()` read is a complete read of the slice; any other a changes-only read from the slice's
position. #53's session (`fcon_server.hosting.session.run_read`) hands the read to the host,
checks each block again and writes it fenced by the task's token, so a worker that lost its
claim writes nothing. Here its ending becomes the engine's: done with the read's counts on the
task; else the read cleaned up, then the task tried again, failed, cancelled, its crash counted,
or, when its lease was lost or the worker stopped it, left for the sweeper.
"""

import logging
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, cast
from uuid import UUID

from fcon_sdk.boundary.frames import ProtocolError
from fcon_sdk.core.partitions import Field, Scheme, Values
from fcon_sdk.values import JsonValue, Partition
from fcon_server.data.reading import Read, clean_up_read, start_read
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
from fcon_server.engine.settings import Settings
from fcon_server.hosting import session
from fcon_server.hosting.session import DatasetChecks, ReadEnding, ReadRequest
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.worker.hosts import Host, HostedCode

log = logging.getLogger("fcon.worker")

OVER_TIME = "over its time limit"
CRASHED = "its package crashed"
INCOMPLETE = "its package said a complete read was done before its last block"


class NoLookups:
    """Lookups as this build answers them: not at all. Pinned, snapshot-backed lookups are build 6's."""

    def records(self, dataset: str, keys: Sequence[str]) -> Mapping[str, Mapping[str, object]]:
        """Refuses the lookup, which ends the read with a lasting error (the host broke no rule, but nothing can answer)."""
        raise ProtocolError(f"looking up {dataset} is not built yet")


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
    """A claimed task as its thread runs it: its claim, the engine's settings, and whether its renewal gave it up."""

    claimed: ClaimedTask
    settings: Settings
    given_up: threading.Event = field(default_factory=threading.Event)


def _partition_of(store: Store, context: Context, claimed: ClaimedTask) -> _Partition:
    """The claimed task's partition, with its dataset's entry and definition at the task's version."""
    params = {"partition_id": claimed.partition_id, "version": claimed.package_version}
    with store.transaction(context) as tx:
        partition = tx.fetch_one(_Partition, _PARTITION, params)
    assert partition is not None  # noqa: S101 - a read task's partition and version are in its tenant's catalog
    return partition


def _request(code: HostedCode, partition: _Partition, complete: bool) -> ReadRequest:
    """What the host is handed: the package, the dataset by its name in the package, and the slice or the position.

    Settings values and secrets are an environment's (area 2): none are handed yet.
    """
    return ReadRequest(
        package=code.hosted.package,
        contract=code.contract,
        modules=(code.module,),
        dataset=partition.dataset_name.removeprefix(f"{partition.package}."),
        position=None if complete else partition.position,
        partition=Partition(partition.values) if partition.values else None,
    )


def _end(store: Store, context: Context, task: RunningTask, read: Read, ending: ReadEnding) -> None:
    """Ends the task as its read ended: done with its counts; else its read cleaned up, then as the ending says.

    A host the supervisor stopped for a lost lease or a stopping worker ends nothing: the sweeper
    returns the task.
    """
    crash = ending.crash
    if ending.outcome == "done":
        with store.transaction(context) as tx:
            finish_read(tx, task.claimed, read.counts())
        return
    read.clean_up()
    if ending.outcome == "lease_lost" or task.given_up.is_set() or (crash is not None and not crash.caused_by_task):
        log.warning("task %s: given up, nothing more written; the sweeper returns it", task.claimed.id)
        return
    with store.transaction(context) as tx:
        if crash is not None and crash.kind == "time_limit":
            retry(tx, task.claimed, task.settings, PassingError(OVER_TIME, spends_try=ending.blocks == 0))
        elif crash is not None:
            end_crashed(tx, task.claimed, task.settings)
        elif ending.outcome == "cancelled":
            finish_cancelled(tx, task.claimed)
        elif ending.outcome == "passing":
            retry(tx, task.claimed, task.settings, PassingError(ending.reason or "", ending.retry_after))
        else:
            fail(tx, task.claimed, LastingError(ending.reason or ""))


def run_read(store: Store, context: Context, task: RunningTask, host: Host, code: HostedCode) -> None:
    """Runs the claimed read task with the host of its package version's `code`, in the task's tenant, and ends it.

    The read is kept under the task's id, so the seal task finds it (engine-tasks, decision 2);
    versions still open under that id, left by an earlier attempt whose lease was lost, are
    cleaned up first.

    A slice with a read open already is tried again later, as a passing error. A host that ends
    before saying how the read ended has crashed: the read is cleaned up and the crash counted on
    the task (`end_crashed`), a third failing it. A host stopped over the time limit is tried
    again; a read that had written a block spends no try. A cancel asked for ends the read at the
    next block. What else writing a block raises is raised; the host is then spent.
    """
    partition = _partition_of(store, context, task.claimed)
    complete = _is_complete(partition)
    clean_up_read(
        store, context, task.claimed.id
    )  # its earlier attempt's, whose lease was lost (engine-tasks, decision 2)
    slices = [cast(Values, partition.values)] if complete else None
    try:
        read = start_read(store, context, _dataset(partition), slices, read_id=task.claimed.id)
    except ReadInProgressError as err:  # another read of the slice is open: its seal or clean-up ends it
        with store.transaction(context) as tx:
            retry(tx, task.claimed, task.settings, PassingError(str(err), spends_try=False))  # waiting is no failure
        return
    host.process.lines_logged = 0  # the host's output is capped per task, so a later task's crash is still logged
    try:
        ending = session.run_read(
            host.process,
            task.claimed,
            task.settings,
            read,
            _request(code, partition, complete),
            DatasetChecks(),
            NoLookups(),
        )
    except BaseException:
        host.stop("protocol")  # it waits for an answer to a block that was not written
        read.clean_up()
        raise
    if ending.crash is not None or host.process.stopped_for is not None:
        host.is_spent = True  # it ended, or the session stopped it
    if ending.outcome == "done" and complete and not ending.complete:  # a seal would take the unseen keys as gone
        ending = replace(ending, outcome="lasting", reason=INCOMPLETE)
    _end(store, context, task, read, ending)
