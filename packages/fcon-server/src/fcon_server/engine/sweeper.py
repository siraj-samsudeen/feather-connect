"""Stub."""

from fcon_server.store.context import Context
from fcon_server.store.transaction import Store


def reclaim_expired_leases(store: Store, sweeper: Context) -> None:
    """Stub."""
