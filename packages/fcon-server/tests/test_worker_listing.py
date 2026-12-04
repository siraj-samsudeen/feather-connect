"""The list of workers (engine-workers, design decisions 5 and 6).

Workers not stopped, those silent for 30 s shown as gone, and the package versions queued reads
need that no live worker hosts.

`fcon workers` prints it; the workers page will show the same. Each test has a tenant of its own.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Caller, Role
from fcon_server.worker.heartbeats import Hosted, beat, start_worker, stop_worker
from fcon_server.worker.listing import list_workers

pytestmark = pytest.mark.database

ORDERS_1 = Hosted("orders", "1.0")


def viewer(context: Context) -> Caller:
    return Caller(context, Role.VIEWER)


def test_a_started_worker_is_listed_with_what_it_hosts(store: Store, tenant: Context):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))

    [listed] = list_workers(store, viewer(tenant)).workers

    assert (listed.id, listed.code_version, listed.hosts, listed.is_gone) == (worker_id, "0.0.0", (ORDERS_1,), False)
    assert abs(datetime.now(UTC) - listed.last_heard_at) < timedelta(seconds=5)


def test_a_worker_silent_for_over_half_a_minute_is_shown_as_gone(
    store: Store, tenant: Context, force_worker: Callable[..., None]
):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))
    force_worker(tenant, worker_id, last_heard_at=datetime.now(UTC) - timedelta(seconds=31))

    [listed] = list_workers(store, viewer(tenant)).workers

    assert listed.is_gone


def test_a_heartbeat_shows_the_worker_heard_from_now(store: Store, tenant: Context, force_worker: Callable[..., None]):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))
    force_worker(tenant, worker_id, last_heard_at=datetime.now(UTC) - timedelta(seconds=31))

    beat(store, tenant, worker_id)

    [listed] = list_workers(store, viewer(tenant)).workers
    assert not listed.is_gone


def test_a_stopped_worker_is_no_longer_listed(store: Store, tenant: Context):
    worker_id = start_worker(store, tenant, "0.0.0", (ORDERS_1,))

    stop_worker(store, tenant, worker_id)

    assert list_workers(store, viewer(tenant)).workers == ()
