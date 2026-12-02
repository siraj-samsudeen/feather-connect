"""Stub."""

from uuid import UUID

from fcon_server.store.transaction import Transaction


def cancel_task(tx: Transaction, task_id: UUID, row_version: int) -> None:
    """Stub."""
    raise NotImplementedError
