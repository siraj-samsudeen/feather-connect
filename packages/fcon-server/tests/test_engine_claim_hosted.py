"""A worker's claim (engine-workers, design decision 5): only tasks of the package versions it hosts, of its kinds.

A worker passes the (package, version) pairs it hosts, the package being the task's flow's in the
catalog, and the kinds it runs. A claim given neither takes any task, as the engine's own tests
claim. Every test starts with no other tenant's task queued (`empty_queue`).
"""

from dataclasses import dataclass
from uuid import UUID

import pytest
from server_kit import a_delivery

from fcon_server.engine.claims import claim
from fcon_server.engine.settings import default_settings
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("empty_queue")]

SETTINGS = default_settings()


@dataclass(frozen=True)
class Package:
    package: str


def package_of(store: Store, tenant: Context, flow_id: UUID) -> str:
    with store.transaction(tenant) as tx:
        found = tx.fetch_one(
            Package,
            "SELECT package FROM fcon.catalog_entry WHERE tenant_id = %(tenant_id)s AND id = %(id)s",
            {"id": flow_id},
        )
    assert found is not None
    return found.package


def add_deliver(store: Store, tenant: Context, flow_id: UUID, version: str) -> UUID:
    with store.transaction(tenant) as tx:
        task_id = add_task(
            tx, NewTask(kind="deliver", flow_id=flow_id, package_version=version, delivery_id=a_delivery(tx))
        )
    assert task_id is not None
    return task_id


def test_a_claim_for_hosted_versions_leaves_tasks_of_other_versions(store: Store, tenant: Context, flow_id: UUID):
    add_deliver(store, tenant, flow_id, "2.0")
    wanted = add_deliver(store, tenant, flow_id, "1.0")

    with store.transaction(tenant) as tx:
        claimed = claim(tx, SETTINGS, hosted=[(package_of(store, tenant, flow_id), "1.0")])

    assert claimed is not None
    assert claimed.id == wanted


def test_a_claim_for_some_kinds_leaves_tasks_of_other_kinds(store: Store, tenant: Context, flow_id: UUID):
    add_deliver(store, tenant, flow_id, "1.0")

    with store.transaction(tenant) as tx:
        claimed = claim(tx, SETTINGS, hosted=[(package_of(store, tenant, flow_id), "1.0")], kinds=["read"])

    assert claimed is None
