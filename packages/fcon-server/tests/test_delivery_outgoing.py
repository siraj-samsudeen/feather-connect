"""A block as a destination gets it (engine-tasks, decision 7): what the deliver task and `fcon data deliver` share."""

from uuid import uuid4

import pytest

from fcon_server.delivery.ledger import Content, Delivery, DeliveryKind
from fcon_server.delivery.outgoing import block_kind


def a_delivery(kind: DeliveryKind, content: Content) -> Delivery:
    return Delivery(uuid4(), uuid4(), uuid4(), uuid4(), None, 1, kind, content, "applying", None, 5, None, 1, None, 1)


@pytest.mark.parametrize(
    ("kind", "content", "told"),
    [("starting", "state", "starting"), ("live", "state", "complete"), ("live", "changes", "changes")],
)
def test_a_destination_is_told_what_each_block_is(kind: DeliveryKind, content: Content, told: str):
    assert block_kind(a_delivery(kind, content)) == told
