"""Fixtures of the server's tests.

`force_task`: sets a task's columns by hand, for the engine's tests that need a state no move
makes yet, or a time the database's clock can't be moved to (ADR 0026).
"""

from collections.abc import Callable
from uuid import UUID

import psycopg
import pytest
from psycopg import sql

from fcon_server.store.context import Context


@pytest.fixture
def force_task(database_url: str) -> Callable[..., None]:
    """A setter of one task's columns, on a connection of its own, committed at once."""

    def force(context: Context, task_id: UUID, **columns: object) -> None:
        """Sets `columns` on the task `task_id` of the context's tenant."""
        sets = sql.SQL(", ").join(
            sql.SQL("{} = {}").format(sql.Identifier(column), sql.Placeholder(column)) for column in columns
        )
        with psycopg.connect(database_url) as connection:
            connection.execute(
                sql.SQL("UPDATE fcon.task SET {} WHERE tenant_id = %(tenant_id)s AND id = %(id)s").format(sets),
                {**columns, "tenant_id": context.tenant_id, "id": task_id},
            )

    return force


@pytest.fixture
def empty_queue(database_url: str) -> None:
    """Cancels every queued task of every tenant, so a claim, which reads across tenants, sees only the test's own.

    Earlier tests leave their tasks queued; none of them looks at its tasks again.
    """
    with psycopg.connect(database_url) as connection:
        connection.execute("UPDATE fcon.task SET state = 'cancelled' WHERE state = 'queued'")
