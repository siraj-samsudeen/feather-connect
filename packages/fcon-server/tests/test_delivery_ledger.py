"""A delivery's moves: round 3's state machine of issue 31, every move at the row version read (design decision 5)."""

import itertools
from collections.abc import Callable
from datetime import UTC, datetime
from typing import get_args
from uuid import UUID

import pytest
from psycopg.types.json import Jsonb

from fcon_server.delivery import ledger
from fcon_server.delivery.ledger import DeliveryState, StateMoveError
from fcon_server.store.context import Context
from fcon_server.store.errors import ChangedBySomeoneElseError
from fcon_server.store.ids import new_id
from fcon_server.store.tables import DELIVERY, PARTITION, VERSION
from fcon_server.store.transaction import Store

ALLOWED = {
    ("waiting", "applying"),
    ("waiting", "held"),
    ("waiting", "skipped"),
    ("applying", "applied"),
    ("applying", "failed"),
    ("failed", "waiting"),
    ("failed", "held"),
    ("failed", "superseded"),
    ("failed", "skipped"),
    ("held", "waiting"),
    ("held", "skipped"),
    ("applied", "reversing"),
    ("reversing", "reversed"),
    *((state, "lost") for state in get_args(DeliveryState.__value__) if state != "lost"),
}
EVERY_MOVE = list(itertools.product(get_args(DeliveryState.__value__), repeat=2))


@pytest.mark.parametrize(("from_state", "to"), sorted(ALLOWED))
def test_round_3_allows_the_move(from_state: DeliveryState, to: DeliveryState):
    assert ledger.can_move(from_state, to)


@pytest.mark.parametrize(("from_state", "to"), [move for move in EVERY_MOVE if move not in ALLOWED])
def test_round_3_refuses_any_other_move(from_state: DeliveryState, to: DeliveryState):
    assert not ledger.can_move(from_state, to)


@pytest.fixture
def delivery_of(store: Store, tenant: Context, new_catalog: Callable[..., tuple[UUID, dict[str, UUID]]]):
    """A maker of a live delivery in a given state, of a sealed version of a slice of a dataset of its own."""

    def make(state: DeliveryState) -> UUID:
        dataset_id, routes = new_catalog(tenant, {"warehouse": {}})
        with store.transaction(tenant) as tx:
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
            delivery = tx.insert(
                DELIVERY,
                {
                    "route_id": routes["warehouse"],
                    "dataset_id": dataset_id,
                    "partition_id": partition["id"],
                    "version_id": version["id"],
                    "commit_number": 1,
                    "kind": "live",
                    "content": "changes",
                    "state": state,
                },
            )
        assert isinstance(delivery["id"], UUID)
        return delivery["id"]

    return make


@pytest.mark.database
def test_a_move_writes_the_new_state_with_its_values(store: Store, tenant: Context, delivery_of: Callable[..., UUID]):
    delivery_id = delivery_of("waiting")
    with store.transaction(tenant) as tx:
        ledger.move(tx, ledger.read(tx, delivery_id), "skipped", {"reason": "not needed"})

    with store.transaction(tenant) as tx:
        moved = ledger.read(tx, delivery_id)

    assert (moved.state, moved.reason, moved.row_version) == ("skipped", "not needed", 2)


@pytest.mark.database
def test_a_move_not_in_the_table_is_refused(store: Store, tenant: Context, delivery_of: Callable[..., UUID]):
    delivery_id = delivery_of("applied")

    with pytest.raises(StateMoveError, match="from applied to waiting"), store.transaction(tenant) as tx:
        ledger.move(tx, ledger.read(tx, delivery_id), "waiting")


@pytest.mark.database
def test_a_move_at_a_version_already_moved_is_changed_by_someone_else(
    store: Store, tenant: Context, delivery_of: Callable[..., UUID]
):
    delivery_id = delivery_of("failed")
    with store.transaction(tenant) as tx:
        read_first = ledger.read(tx, delivery_id)
    with store.transaction(tenant) as tx:
        ledger.move(tx, ledger.read(tx, delivery_id), "waiting")

    with pytest.raises(ChangedBySomeoneElseError), store.transaction(tenant) as tx:
        ledger.move(tx, read_first, "skipped", {"reason": "late"})


@pytest.mark.database
def test_a_delivery_not_there_is_not_found(store: Store, tenant: Context):
    with pytest.raises(LookupError), store.transaction(tenant) as tx:
        ledger.read(tx, new_id())
