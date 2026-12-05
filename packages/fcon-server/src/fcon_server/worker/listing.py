"""The list of workers (engine-workers, design decisions 5 and 6): for `fcon workers` and the workers page.

Workers not stopped, each shown as gone once silent for `GONE_AFTER` by the database's clock
(ADR 0029); and the package versions that queued reads need and no live worker hosts, so an
operator sees why that work waits. A read's package is its flow's, from the catalog.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast
from uuid import UUID

from fcon_server.store.transaction import Store
from fcon_server.users.rights import Action, Caller, require
from fcon_server.worker.heartbeats import Hosted, HostState

GONE_AFTER = timedelta(seconds=30)  # three heartbeats of 10 s missed (#42 round 3)


@dataclass(frozen=True)
class ListedWorker:
    """A worker as the list shows it: what it runs and hosts, each host's state, when last heard from, and whether it is gone."""

    id: UUID
    code_version: str
    hosts: tuple[Hosted, ...]
    states: Mapping[Hosted, HostState]
    last_heard_at: datetime
    is_gone: bool


@dataclass(frozen=True)
class WorkerListing:
    """The workers not stopped, and the package versions queued reads need that no live worker hosts."""

    workers: tuple[ListedWorker, ...]
    unhosted: tuple[Hosted, ...]


@dataclass(frozen=True)
class _Worker:
    """A worker's row as the list's query reads it."""

    id: UUID
    code_version: str
    hosts: object
    last_heard_at: datetime
    is_gone: bool


_WORKERS = """
    SELECT id, code_version, hosts, last_heard_at, last_heard_at < statement_timestamp() - %(gone_after)s AS is_gone
    FROM fcon.worker
    WHERE tenant_id = %(tenant_id)s AND stopped_at IS NULL
    ORDER BY started_at, id
"""


# Queued reads' package versions with no live worker (heard from within GONE_AFTER) hosting them.
_UNHOSTED = """
    SELECT DISTINCT flow.package, task.package_version AS version
    FROM fcon.task AS task
    JOIN fcon.catalog_entry AS flow ON flow.tenant_id = task.tenant_id AND flow.id = task.flow_id
    WHERE task.tenant_id = %(tenant_id)s AND flow.tenant_id = %(tenant_id)s
        AND task.kind = 'read' AND task.state = 'queued'
        AND NOT EXISTS (
            SELECT FROM fcon.worker AS worker, jsonb_array_elements(worker.hosts) AS host
            WHERE worker.tenant_id = %(tenant_id)s AND worker.stopped_at IS NULL
                AND worker.last_heard_at >= statement_timestamp() - %(gone_after)s
                AND host ->> 'package' = flow.package AND host ->> 'version' = task.package_version
        )
    ORDER BY 1, 2
"""


def _states(hosts: object) -> dict[Hosted, HostState]:
    """The package versions in a row's `hosts` and their states, as the heartbeat wrote them, in its order."""
    return {
        Hosted(each["package"], each["version"]): cast(HostState, each["state"])
        for each in cast(list[dict[str, str]], hosts)
    }


def list_workers(store: Store, caller: Caller) -> WorkerListing:
    """The workers not stopped, oldest first, and the versions no live worker hosts; for anyone who may see the overview."""
    require(store, caller, Action.SEE_OVERVIEW)
    with store.transaction(caller.context) as tx:
        rows = tx.fetch_all(_Worker, _WORKERS, {"gone_after": GONE_AFTER})
        unhosted = tx.fetch_all(Hosted, _UNHOSTED, {"gone_after": GONE_AFTER})
    workers = (
        ListedWorker(row.id, row.code_version, tuple(states), states, row.last_heard_at, row.is_gone)
        for row in rows
        for states in [_states(row.hosts)]
    )
    return WorkerListing(tuple(workers), tuple(unhosted))
