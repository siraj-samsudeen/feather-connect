"""A worker's row in `fcon.worker`: written when it starts, moved by its heartbeat, closed when it stops (decision 6).

The supervisor calls these; the list of workers (`listing`) reads the rows. A heartbeat and a stop
move only their own columns, by the database's clock (ADR 0029), without an audit record, as a
lease's renewal does: they are no edit a person makes.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from fcon_server.store.context import Context
from fcon_server.store.tables import WORKER
from fcon_server.store.transaction import Store


@dataclass(frozen=True)
class Hosted:
    """A package version a worker hosts: its package's name and its version."""

    package: str
    version: str


# A hosted version's state (R2.18): running while the worker serves it (its hosts started on
# demand), starting while its first host has not answered yet, failing once its host failed to
# start, until a host of it answers.
type HostState = Literal["starting", "running", "failing"]


def hosts_json(states: Mapping[Hosted, HostState]) -> Jsonb:
    """The hosted package versions as the row's `hosts` holds them: a list of {"package", "version", "state"}."""
    return Jsonb([{"package": each.package, "version": each.version, "state": state} for each, state in states.items()])


# Rows of workers stopped or silent for over a week, removed as housekeeping when a worker starts
# so the table stays small (decision 6): no edit a person makes, so no audit record.
_REMOVE_OLD = """
    DELETE FROM fcon.worker
    WHERE tenant_id = %(tenant_id)s
        AND (stopped_at < statement_timestamp() - %(kept)s OR last_heard_at < statement_timestamp() - %(kept)s)
"""
KEPT_FOR = timedelta(days=7)


def start_worker(store: Store, context: Context, code_version: str, hosted: tuple[Hosted, ...]) -> UUID:
    """Adds the row of a worker starting now, running the product's `code_version`, its hosts running; gives its id.

    Rows of workers stopped or gone for over `KEPT_FOR` are removed first.
    """
    with store.transaction(context) as tx:
        tx.execute(_REMOVE_OLD, {"kept": KEPT_FOR})
        hosts = hosts_json(dict.fromkeys(hosted, "running"))
        values = {"code_version": code_version, "hosts": hosts, "started_at": tx.now()}
        key = tx.insert(WORKER, values)
    return UUID(str(key["id"]))


# Only when it was last heard from and its hosts' states move: no new row version, no audit
# record (see above).
_BEAT = """
    UPDATE fcon.worker SET last_heard_at = statement_timestamp(), hosts = %(hosts)s
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


def beat(store: Store, context: Context, worker_id: UUID, states: Mapping[Hosted, HostState]) -> None:
    """Marks the worker as heard from now, by the database's clock, with its hosts' `states`, in a transaction of its own."""
    with store.transaction(context) as tx:
        tx.execute(_BEAT, {"id": worker_id, "hosts": hosts_json(states)})


_STOP = """
    UPDATE fcon.worker SET stopped_at = statement_timestamp()
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


def stop_worker(store: Store, context: Context, worker_id: UUID) -> None:
    """Marks the worker as stopped cleanly now: the list of workers leaves it out."""
    with store.transaction(context) as tx:
        tx.execute(_STOP, {"id": worker_id})
