"""A worker's row in `fcon.worker`: written when it starts, moved by its heartbeat, closed when it stops (decision 6).

The supervisor calls these; the list of workers (`listing`) reads the rows. A heartbeat and a stop
move only their own columns, by the database's clock (ADR 0029), without an audit record, as a
lease's renewal does: they are no edit a person makes.
"""

from dataclasses import dataclass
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


def hosts_json(hosted: tuple[Hosted, ...]) -> Jsonb:
    """The hosted package versions as the row's `hosts` holds them: a list of {"package", "version"}."""
    return Jsonb([{"package": each.package, "version": each.version} for each in hosted])


def start_worker(store: Store, context: Context, code_version: str, hosted: tuple[Hosted, ...]) -> UUID:
    """Adds the row of a worker starting now, running the product's `code_version`; gives its id."""
    with store.transaction(context) as tx:
        values = {"code_version": code_version, "hosts": hosts_json(hosted), "started_at": tx.now()}
        key = tx.insert(WORKER, values)
    return UUID(str(key["id"]))
