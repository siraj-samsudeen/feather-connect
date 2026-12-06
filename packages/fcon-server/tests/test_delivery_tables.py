"""The ledger's tables keep their own rules (delivery-ledger, design § Tables).

The keys, the who-and-when columns and the tenant-first indexes are checked for every table by
`test_tables`; these are the rules particular to these tables.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from fcon_server.store.context import Context
from fcon_server.store.errors import AlreadyExistsError, StoreError
from fcon_server.store.ids import new_id
from fcon_server.store.tables import DELIVERY, DELIVERY_BLOCK, PARTITION, TASK, VERSION
from fcon_server.store.transaction import Store

type Catalog = tuple[UUID, dict[str, UUID]]

pytestmark = pytest.mark.database


def broken_rule(error: StoreError) -> str | None:
    cause = error.__cause__
    return cause.diag.constraint_name if isinstance(cause, psycopg.Error) else None


def query(url: str, text: bytes) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as connection:
        return connection.execute(text).fetchall()


def a_delivery(store: Store, tenant: Context, catalog: Catalog, **values: object) -> dict[str, object]:
    """A sealed version of a slice of the catalog's dataset, and the values of a live delivery of it."""
    with store.transaction(tenant) as tx:
        dataset_id, routes = catalog
        partition = tx.insert(PARTITION, {"dataset_id": dataset_id, "values": Jsonb({}), "values_key": "{}"})
        version = tx.insert(
            VERSION,
            {
                "dataset_id": dataset_id,
                "partition_id": partition["id"],
                "read_id": new_id(),
                "kind": "complete",
                "state": "sealed",
                "number": 1,
                "commit_number": 1,
                "read_started_at": datetime.now(UTC),
            },
        )
    return {
        "route_id": routes["warehouse"],
        "dataset_id": dataset_id,
        "partition_id": partition["id"],
        "version_id": version["id"],
        "commit_number": 1,
        "kind": "live",
        "content": "changes",
        "state": "waiting",
        **values,
    }


@pytest.fixture
def catalog(tenant: Context, new_catalog: Callable[[Context, dict[str, dict[str, object]]], Catalog]) -> Catalog:
    return new_catalog(tenant, {"warehouse": {}})


def test_a_route_gets_one_live_delivery_of_a_version(store: Store, tenant: Context, catalog: Catalog):
    values = a_delivery(store, tenant, catalog)
    with store.transaction(tenant) as tx:
        tx.insert(DELIVERY, values)

    with pytest.raises(AlreadyExistsError), store.transaction(tenant) as tx:
        tx.insert(DELIVERY, values)


def test_a_replay_of_a_version_is_a_delivery_beside_its_live_one(store: Store, tenant: Context, catalog: Catalog):
    values = a_delivery(store, tenant, catalog)
    with store.transaction(tenant) as tx:
        tx.insert(DELIVERY, values)

        assert tx.insert(DELIVERY, {**values, "kind": "replay"})


def test_a_delivery_of_changes_names_its_version(store: Store, tenant: Context, catalog: Catalog):
    values = a_delivery(store, tenant, catalog, version_id=None)

    with pytest.raises(StoreError) as refused, store.transaction(tenant) as tx:
        tx.insert(DELIVERY, values)

    assert broken_rule(refused.value) == "delivery_changes_of_version"


@pytest.mark.parametrize(("column", "rule"), [("kind", "delivery_kind"), ("content", "delivery_content")])
def test_a_delivery_takes_only_a_known_word(store: Store, tenant: Context, catalog: Catalog, column: str, rule: str):
    values = a_delivery(store, tenant, catalog, **{column: "other"})

    with pytest.raises(StoreError) as refused, store.transaction(tenant) as tx:
        tx.insert(DELIVERY, values)

    assert broken_rule(refused.value) == rule


def test_a_block_of_a_delivery_is_marked_done_once(store: Store, tenant: Context, catalog: Catalog):
    with store.transaction(tenant) as tx:
        delivery = tx.insert(DELIVERY, a_delivery(store, tenant, catalog))
        block = {"delivery_id": delivery["id"], "number": 1, "idempotency_key": "k"}
        tx.insert(DELIVERY_BLOCK, block)

        assert tx.insert_if_absent(DELIVERY_BLOCK, block) is None


def test_answers_are_split_by_their_time_made(database_url: str):
    assert query(database_url, b"SELECT pg_get_partkeydef('fcon.delivery_answer'::regclass)") == [
        ("RANGE (created_at)",)
    ]


def test_a_deliver_task_names_a_delivery_that_exists(store: Store, tenant: Context, flow_id: UUID):
    task = {"kind": "deliver", "state": "queued", "flow_id": flow_id, "package_version": "1.0"}

    with pytest.raises(StoreError) as refused, store.transaction(tenant) as tx:
        tx.insert(TASK, {**task, "delivery_id": new_id(), "priority": "normal"})

    assert broken_rule(refused.value) == "task_of_delivery"


def test_a_token_is_no_hold_approver_unless_made_one(database_url: str):
    rows = query(
        database_url,
        b"SELECT column_default, is_nullable FROM information_schema.columns"
        b" WHERE table_schema = 'fcon' AND table_name = 'api_token' AND column_name = 'is_hold_approver'",
    )

    assert rows == [("false", "NO")]


def test_a_route_gets_one_state_delivery_of_a_kind_per_slice_and_commit(
    store: Store, tenant: Context, catalog: Catalog
):
    values = a_delivery(store, tenant, catalog, kind="moved_out", content="state", version_id=None)
    with store.transaction(tenant) as tx:
        tx.insert(DELIVERY, values)

    with pytest.raises(AlreadyExistsError), store.transaction(tenant) as tx:
        tx.insert(DELIVERY, values)
