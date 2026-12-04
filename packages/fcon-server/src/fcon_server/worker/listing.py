"""The list of workers (engine-workers, design decisions 5 and 6): for `fcon workers` and the workers page.

Workers not stopped, each shown as gone once silent for `GONE_AFTER` by the database's clock
(ADR 0029).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast
from uuid import UUID

from fcon_server.store.transaction import Store
from fcon_server.users.rights import Action, Caller, require
from fcon_server.worker.heartbeats import Hosted

GONE_AFTER = timedelta(seconds=30)  # three heartbeats of 10 s missed (#42 round 3)


@dataclass(frozen=True)
class ListedWorker:
    """A worker as the list shows it: what it runs and hosts, when last heard from, and whether it is gone."""

    id: UUID
    code_version: str
    hosts: tuple[Hosted, ...]
    last_heard_at: datetime
    is_gone: bool


@dataclass(frozen=True)
class WorkerListing:
    """The workers not stopped."""

    workers: tuple[ListedWorker, ...]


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


def _hosted(hosts: object) -> tuple[Hosted, ...]:
    """The package versions in a row's `hosts`, as the heartbeat wrote them."""
    return tuple(Hosted(each["package"], each["version"]) for each in cast(list[dict[str, str]], hosts))


def list_workers(store: Store, caller: Caller) -> WorkerListing:
    """The workers not stopped, oldest first; for anyone who may see the overview."""
    require(store, caller, Action.SEE_OVERVIEW)
    with store.transaction(caller.context) as tx:
        rows = tx.fetch_all(_Worker, _WORKERS, {"gone_after": GONE_AFTER})
    workers = (
        ListedWorker(row.id, row.code_version, _hosted(row.hosts), row.last_heard_at, row.is_gone) for row in rows
    )
    return WorkerListing(tuple(workers))
