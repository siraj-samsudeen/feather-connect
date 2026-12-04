"""Fixtures of the server's tests.

`new_flow` and `new_partition`: makers of a flow in the catalog and of a partition, each of a
tenant's own, for the engine's tests, whose runs and tasks name them by foreign key; `flow_id`:
one flow of the test's tenant.
`force_task`, `force_run` and `force_worker`: set a task's, a run's or a worker's columns by hand, for the engine's tests that
need a state no move makes yet, or a time the database's clock can't be moved to (ADR 0029).
"""

import secrets
from collections.abc import Callable
from uuid import UUID

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.tables import CATALOG_ENTRY, PACKAGE_VERSION, PARTITION
from fcon_server.store.transaction import Store


@pytest.fixture
def new_flow(store: Store) -> Callable[[Context], UUID]:
    """A maker of flows in the tenant's catalog, each in a package version of its own."""

    def make(context: Context) -> UUID:
        """Records a package version declaring one flow, through the store, and gives the flow's id."""
        package = f"flows-{secrets.token_hex(3)}"
        with store.transaction(context) as tx:
            version = tx.insert(PACKAGE_VERSION, {"package": package, "version": "1.0", "checksum": "0" * 64})
            entry = tx.insert(
                CATALOG_ENTRY,
                {
                    "kind": "flow",
                    "name": f"{package}.daily",
                    "package": package,
                    "package_version_id": version["id"],
                    "is_in_code": True,
                },
            )
        assert isinstance(entry["id"], UUID)
        return entry["id"]

    return make


@pytest.fixture
def flow_id(tenant: Context, new_flow: Callable[[Context], UUID]) -> UUID:
    """A flow in the catalog of the test's tenant."""
    return new_flow(tenant)


@pytest.fixture
def new_partition(store: Store) -> Callable[[Context], UUID]:
    """A maker of partitions of the tenant, each the one slice of a dataset of its own."""

    def make(context: Context) -> UUID:
        """Adds a partition through the store and gives its id."""
        with store.transaction(context) as tx:
            key = tx.insert(PARTITION, {"dataset_id": new_id(), "values": Jsonb({}), "values_key": "{}"})
        assert isinstance(key["id"], UUID)
        return key["id"]

    return make


def _forcer(database_url: str, table: str) -> Callable[..., None]:
    """A setter of one row's columns in the engine's `table`, on a connection of its own, committed at once."""

    def force(context: Context, row_id: UUID, **columns: object) -> None:
        """Sets `columns` on the row `row_id` of the context's tenant."""
        sets = sql.SQL(", ").join(
            sql.SQL("{} = {}").format(sql.Identifier(column), sql.Placeholder(column)) for column in columns
        )
        with psycopg.connect(database_url) as connection:
            connection.execute(
                sql.SQL("UPDATE {} SET {} WHERE tenant_id = %(tenant_id)s AND id = %(id)s").format(
                    sql.Identifier("fcon", table), sets
                ),
                {**columns, "tenant_id": context.tenant_id, "id": row_id},
            )

    return force


@pytest.fixture
def force_task(database_url: str) -> Callable[..., None]:
    """A setter of one task's columns, on a connection of its own, committed at once."""
    return _forcer(database_url, "task")


@pytest.fixture
def force_run(database_url: str) -> Callable[..., None]:
    """A setter of one run's columns, on a connection of its own, committed at once."""
    return _forcer(database_url, "run")


@pytest.fixture
def force_worker(database_url: str) -> Callable[..., None]:
    """A setter of one worker's columns, on a connection of its own, committed at once."""
    return _forcer(database_url, "worker")


@pytest.fixture
def empty_queue(database_url: str) -> None:
    """Cancels every queued task of every tenant, so a claim, which reads across tenants, sees only the test's own.

    Earlier tests leave their tasks queued; none of them looks at its tasks again.
    """
    with psycopg.connect(database_url) as connection:
        connection.execute("UPDATE fcon.task SET state = 'cancelled' WHERE state = 'queued'")
