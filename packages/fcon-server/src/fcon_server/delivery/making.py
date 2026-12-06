"""Deliveries made in the seal's transaction, after its commit number (design decisions 1, 2, 5 and 7).

`add_deliveries` is the seal's last step: the routes are read after the dataset's progress row
lock, so a route being added is either seen by this seal or starts from a commit that includes
it. Each version stored gets one `live` delivery per route in the code and on (a paused route
included), `ON CONFLICT DO NOTHING` on (route, version). A route that replaces whole slices gets
the slice's state, and the state of each slice a record moved out of (`moved_out`). Under the
route's `approval: always` each delivery is made held, with its hold. Under
`supersede-automatically: on` a version that holds everything (a complete one, or a state)
supersedes the route's failed deliveries of its slice, and its delivery is switched to the state.

Lock order (the design's adversarial review, point 6): after the seal's locks, the route-and-slice
locks, sorted, then delivery rows in id order. A failed delivery that moved meanwhile is skipped,
never "changed by someone else".
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from fcon_server.data.versions import VersionKind
from fcon_server.delivery import ledger
from fcon_server.delivery.ledger import Content, Delivery, DeliveryKind
from fcon_server.delivery.order import lock_slices
from fcon_server.delivery.routes import Route, routes_of
from fcon_server.store.tables import DELIVERY, HOLD
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class Sealed:
    """A version a seal stored: its slice, its kind, its commit number and the slices its records moved from."""

    version_id: UUID
    partition_id: UUID
    kind: VersionKind
    commit_number: int
    moved_from: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class _New:
    """A delivery to make for a route: its slice, its version (None for a state), commit, kind and content."""

    partition_id: UUID
    version_id: UUID | None
    commit_number: int
    kind: DeliveryKind
    content: Content


def add_deliveries(tx: Transaction, dataset_id: UUID, sealed: Sequence[Sealed]) -> None:
    """Makes each route's deliveries of the versions a seal stored, inside the seal's transaction."""
    if not sealed:
        return
    routes = [route for route in routes_of(tx, dataset_id) if route.setting("on") == "on"]
    lock_slices(tx, [(route.id, partition_id) for route in routes for partition_id in _slices(route, sealed)])
    for route in routes:
        for version in sealed:
            _add(tx, dataset_id, route, _live(tx, route, version))
            if route.replaces_slices:
                for old in version.moved_from:
                    _add(tx, dataset_id, route, _New(old, None, version.commit_number, "moved_out", "state"))


def _slices(route: Route, sealed: Sequence[Sealed]) -> list[UUID]:
    """Every slice the seal makes the route a delivery of."""
    return [
        partition_id
        for version in sealed
        for partition_id in (version.partition_id, *(version.moved_from if route.replaces_slices else ()))
    ]


def _live(tx: Transaction, route: Route, version: Sealed) -> _New:
    """The version's live delivery for the route; a state when the route replaces slices or it supersedes."""
    content: Content = "state" if route.replaces_slices else "changes"
    holds_everything = version.kind == "complete" or content == "state"
    if route.setting("supersede-automatically") == "on" and holds_everything and _supersede(tx, route, version):
        content = "state"
    return _New(version.partition_id, version.version_id, version.commit_number, "live", content)


_FAILED = (
    "SELECT"
    + ledger.DELIVERY_COLUMNS
    + """FROM fcon.delivery
    WHERE tenant_id = %(tenant_id)s AND route_id = %(route_id)s AND partition_id = %(partition_id)s
        AND state = 'failed' AND commit_number < %(commit_number)s
    ORDER BY id FOR UPDATE"""
)


def _supersede(tx: Transaction, route: Route, version: Sealed) -> bool:
    """Supersedes the route's failed deliveries of the version's slice; gives whether there was one.

    Read `FOR UPDATE`: a row that moved meanwhile no longer matches, so it is skipped.
    """
    params = {"route_id": route.id, "partition_id": version.partition_id, "commit_number": version.commit_number}
    failed = tx.fetch_all(Delivery, _FAILED, params)
    for delivery in failed:
        ledger.move(tx, delivery, "superseded", {"reason": f"superseded by commit {version.commit_number}"})
    return bool(failed)


def _add(tx: Transaction, dataset_id: UUID, route: Route, new: _New) -> None:
    """Adds the delivery unless it is there already; held, with its hold, when the route needs approval."""
    held = route.setting("approval") == "always"
    key = tx.insert_if_absent(
        DELIVERY,
        {
            "route_id": route.id,
            "dataset_id": dataset_id,
            "partition_id": new.partition_id,
            "version_id": new.version_id,
            "commit_number": new.commit_number,
            "kind": new.kind,
            "content": new.content,
            "state": "held" if held else "waiting",
            "package_version_id": route.package_version_id,
        },
    )
    if key is not None and held:
        tx.insert(
            HOLD,
            {
                "kind": "delivery",
                "route_id": route.id,
                "dataset_id": dataset_id,
                "delivery_id": key["id"],
                "state": "waiting",
            },
        )
