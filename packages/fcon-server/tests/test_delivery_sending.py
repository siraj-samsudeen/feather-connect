"""What a sender asks the ledger while it sends (delivery-ledger, design decisions 1 and 4, adversarial review 1 to 3).

The blocks still to send, each maybe sent when an earlier attempt started it and none recorded
it; each block's changes, from the version, the slice's state as of the delivery's commit, or the
records released into it; never a key the route already holds newer; and the attempt's lease,
which every service checks.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

import psycopg
import pytest
from server_kit import Ledger, a_catalog, an_order

from fcon_server.delivery import order, routes, sending
from fcon_server.delivery.order import Started
from fcon_server.delivery.sending import BlockToSend, Change, LeaseLostError
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.tables import CROSS_REFERENCE, DELIVERY_BLOCK, HOLD, WAITING_RECORD
from fcon_server.store.transaction import Store, Transaction

pytestmark = pytest.mark.database

type SetSetting = Callable[[Context, UUID, str, str], None]


def end_lease(database_url: str, delivery_id: UUID) -> None:
    with psycopg.connect(database_url) as connection:
        connection.execute(
            b"UPDATE fcon.delivery_attempt SET lease_ends_at = statement_timestamp() - interval '1 second'"
            b" WHERE delivery_id = %s",
            [delivery_id],
        )


@dataclass(frozen=True)
class Lease:
    block_started: int | None
    seconds_left: float


def lease_of(warehouse: Ledger, attempt: Started) -> Lease:
    with warehouse.store.transaction(warehouse.tenant) as tx:
        found = tx.fetch_one(
            Lease,
            "SELECT block_started, extract(epoch FROM lease_ends_at - statement_timestamp())::float AS seconds_left"
            " FROM fcon.delivery_attempt WHERE tenant_id = %(tenant_id)s AND delivery_id = %(id)s"
            " AND number = %(number)s",
            {"id": attempt.delivery_id, "number": attempt.attempt},
        )
    assert found is not None
    return found


def test_renewing_moves_the_lease_on(warehouse: Ledger):
    delivery_id = warehouse.seal(an_order(1001))
    attempt = warehouse.run(lambda tx: order.start(tx, delivery_id, lease=timedelta(seconds=5)))
    assert isinstance(attempt, Started)

    warehouse.run(lambda tx: sending.renew(tx, attempt))

    assert lease_of(warehouse, attempt).seconds_left > 20


def test_an_attempt_whose_lease_passed_is_lost(warehouse: Ledger, database_url: str):
    delivery_id = warehouse.seal(an_order(1001))
    attempt = warehouse.started(delivery_id)
    end_lease(database_url, delivery_id)

    with pytest.raises(LeaseLostError):
        warehouse.run(lambda tx: sending.renew(tx, attempt))


def test_an_attempt_that_another_ended_is_lost(warehouse: Ledger, database_url: str):
    delivery_id = warehouse.seal(an_order(1001))
    first = warehouse.started(delivery_id)
    end_lease(database_url, delivery_id)
    warehouse.started(delivery_id)

    with pytest.raises(LeaseLostError):
        warehouse.run(lambda tx: sending.blocks_to_send(tx, first))


def test_a_block_started_is_recorded_on_the_attempt(warehouse: Ledger):
    attempt = warehouse.started(warehouse.seal(an_order(1001)))

    warehouse.run(lambda tx: sending.mark_block_started(tx, attempt, 0))

    assert lease_of(warehouse, attempt).block_started == 0


def test_a_version_of_changes_is_sent_one_block_to_each_of_its_blocks(warehouse: Ledger):
    attempt = warehouse.started(warehouse.seal(an_order(1001), an_order(1002), an_order(1003), block_size=2))

    assert warehouse.run(lambda tx: sending.blocks_to_send(tx, attempt)) == [
        BlockToSend(0, maybe_sent=False),
        BlockToSend(1, maybe_sent=False),
    ]


def test_a_blocks_changes_are_its_records_in_order(warehouse: Ledger):
    attempt = warehouse.started(warehouse.seal(an_order(1001), an_order(1002), an_order(1003), block_size=2))

    block = warehouse.run(lambda tx: sending.block_changes(tx, attempt, 1))

    assert block.changes == [Change("1003#0", "1003", "upsert", {**an_order(1003)}, 2, 0)]


def test_a_record_left_unchanged_is_not_sent(warehouse: Ledger):
    warehouse.seal(an_order(1001), an_order(1002))
    warehouse.move(warehouse.deliveries()[0], "skipped")
    attempt = warehouse.started(warehouse.seal(an_order(1001), an_order(1002, amount="12.00")))

    block = warehouse.run(lambda tx: sending.block_changes(tx, attempt, 0))

    assert [change.key for change in block.changes] == ["1002"]


def test_a_deleted_record_is_sent_as_a_delete_of_its_key(warehouse: Ledger):
    warehouse.seal(an_order(1001), an_order(1002))
    warehouse.move(warehouse.deliveries()[0], "skipped")
    attempt = warehouse.started(warehouse.seal(an_order(1001), slices=[{"day": "2026-10-18"}]))

    block = warehouse.run(lambda tx: sending.block_changes(tx, attempt, 0))

    assert [(change.key, change.op, change.fields) for change in block.changes] == [
        ("1002", "delete", {"order_id": "1002"})
    ]


def test_a_crash_after_a_block_resumes_at_the_next_maybe_sent(warehouse: Ledger, database_url: str):
    delivery_id = warehouse.seal(an_order(1001), an_order(1002), block_size=1)
    first = warehouse.started(delivery_id)

    def send_block_0_then_start_block_1(tx: Transaction) -> None:
        sending.mark_block_started(tx, first, 0)
        tx.insert(DELIVERY_BLOCK, {"delivery_id": delivery_id, "number": 0, "idempotency_key": "k0"})
        sending.mark_block_started(tx, first, 1)

    warehouse.run(send_block_0_then_start_block_1)
    end_lease(database_url, delivery_id)
    second = warehouse.started(delivery_id)

    assert warehouse.run(lambda tx: sending.blocks_to_send(tx, second)) == [BlockToSend(1, maybe_sent=True)]


@pytest.fixture
def whole_slices(store: Store, tenant: Context, set_setting: SetSetting) -> Ledger:
    dataset_id, routes = a_catalog(store, tenant, {"archive": {"write_mode": "replace_slice"}})
    set_setting(tenant, routes["archive"], "batch-size", "2")
    return Ledger(store, tenant, dataset_id, routes["archive"])


def test_a_slices_state_is_sent_in_blocks_of_the_routes_batch_size(whole_slices: Ledger):
    attempt = whole_slices.started(whole_slices.seal(an_order(1003), an_order(1001), an_order(1002)))

    assert whole_slices.run(lambda tx: sending.blocks_to_send(tx, attempt)) == [
        BlockToSend(0, maybe_sent=False),
        BlockToSend(1, maybe_sent=False),
    ]


def test_a_slices_state_is_sent_in_key_order(whole_slices: Ledger):
    attempt = whole_slices.started(whole_slices.seal(an_order(1003), an_order(1001), an_order(1002)))

    blocks = whole_slices.run(lambda tx: [sending.block_changes(tx, attempt, number) for number in (0, 1)])

    assert [[change.key for change in block.changes] for block in blocks] == [["1001", "1002"], ["1003"]]


def test_a_slices_state_is_read_as_of_the_deliverys_commit(whole_slices: Ledger):
    first = whole_slices.seal(an_order(1001))
    whole_slices.seal(an_order(1002))
    attempt = whole_slices.started(first)

    block = whole_slices.run(lambda tx: sending.block_changes(tx, attempt, 0))

    assert [change.key for change in block.changes] == ["1001"]


def test_a_key_the_route_holds_newer_is_left_out_and_counted_replaced(warehouse: Ledger):
    older = warehouse.seal(an_order(1001), an_order(1002))
    attempt = warehouse.started(older)

    def newer_on_the_route(tx: Transaction) -> None:
        cross_reference = {"route_id": warehouse.route_id, "dataset_id": warehouse.dataset_id, "delivery_id": older}
        tx.insert(CROSS_REFERENCE, {**cross_reference, "key": "1001", "change_id": "1001#0", "applied_commit": 9})

    warehouse.run(newer_on_the_route)

    block = warehouse.run(lambda tx: sending.block_changes(tx, attempt, 0))

    assert ([change.key for change in block.changes], block.replaced) == (["1002"], 1)


def test_the_pieces_sent_of_a_key_are_its_cross_references(warehouse: Ledger):
    delivery_id = warehouse.seal(an_order(1001))

    def two_pieces(tx: Transaction) -> None:
        values = {"route_id": warehouse.route_id, "dataset_id": warehouse.dataset_id, "delivery_id": delivery_id}
        tx.insert(CROSS_REFERENCE, {**values, "key": "1001", "change_id": "1001#0", "applied_commit": 1})
        tx.insert(
            CROSS_REFERENCE,
            {**values, "key": "1001", "change_id": "1001#1", "destination_id": "W-7", "applied_commit": 1},
        )

    warehouse.run(two_pieces)

    assert warehouse.run(lambda tx: sending.stored_pieces(tx, warehouse.route_id, "1001")) == {
        "1001#0": None,
        "1001#1": "W-7",
    }


def test_a_delivery_of_released_records_sends_those_records(warehouse: Ledger):
    held = warehouse.seal(an_order(1001), an_order(1002))
    released = warehouse.seal(an_order(1003))

    def release_1002_into(tx: Transaction) -> None:
        version = warehouse.read(held).version_id
        hold = tx.insert(
            HOLD,
            {
                "kind": "records",
                "route_id": warehouse.route_id,
                "dataset_id": warehouse.dataset_id,
                "delivery_id": held,
                "state": "waiting",
            },
        )
        tx.insert(
            WAITING_RECORD,
            {
                "route_id": warehouse.route_id,
                "delivery_id": held,
                "version_id": version,
                "block_number": 1,
                "row_index": 1,
                "key": "1002",
                "waits_for": "approval",
                "hold_id": hold["id"],
                "state": "released",
                "released_delivery_id": released,
            },
        )
        tx.execute(
            "UPDATE fcon.delivery SET content = 'records', kind = 'released', version_id = NULL"
            " WHERE tenant_id = %(tenant_id)s AND id = %(id)s",
            {"id": released},
        )

    warehouse.run(release_1002_into)
    warehouse.move(held, "skipped")
    attempt = warehouse.started(released)

    blocks = warehouse.run(lambda tx: (sending.blocks_to_send(tx, attempt), sending.block_changes(tx, attempt, 0)))

    assert [(change.key, change.fields["amount"]) for change in blocks[1].changes] == [("1002", "10.00")]
    assert blocks[0] == [BlockToSend(0, maybe_sent=False)]


def test_another_tenants_delivery_is_not_found(warehouse: Ledger, new_tenant: Callable[[], Context]):
    attempt = warehouse.started(warehouse.seal(an_order(1001)))

    with pytest.raises(LookupError), warehouse.store.transaction(new_tenant()) as tx:
        sending.blocks_to_send(tx, attempt)


def test_a_dataset_not_in_the_catalog_is_not_found(warehouse: Ledger):
    with pytest.raises(LookupError):
        warehouse.run(lambda tx: routes.dataset_of(tx, new_id()))
