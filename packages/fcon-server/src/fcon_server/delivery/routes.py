"""A route as the ledger reads it: its catalog entry, its current definition and its settings in force.

A route belongs to the dataset its current definition names (`fcon_sdk.catalog`'s `dataset`). A
setting's value in force is the operator's, else the code's, else the product's default, as
`fcon_server.catalog.operator_settings` decides; here it is read for many routes at once.
"""

from dataclasses import dataclass
from uuid import UUID

from fcon_server.catalog.known_settings import Kind, setting_named
from fcon_server.store.transaction import Transaction


@dataclass(frozen=True)
class Route:
    """A route in the code: its id, the package version its definition is from, its write mode and its settings.

    `chosen` holds the code's values with the operator's over them; a setting neither gives is
    the product's default (`setting`).
    """

    id: UUID
    package_version_id: UUID
    write_mode: str
    chosen: dict[str, str]

    def setting(self, name: str) -> str:
        """The value in force of the route's setting `name`."""
        return self.chosen.get(name, setting_named(Kind.ROUTE, name).default)

    @property
    def replaces_slices(self) -> bool:
        """Whether the route replaces whole slices, so it always gets a slice's state."""
        return self.write_mode == "replace_slice"


# One query for both: a route by its id, or the routes of a dataset (the other parameter null).
_ROUTES = """
    SELECT e.id, e.package_version_id, d.definition ->> 'write_mode' AS write_mode,
        COALESCE(d.definition -> 'settings', '{}'::jsonb) || COALESCE(o.chosen, '{}'::jsonb) AS chosen
    FROM fcon.catalog_entry e
    JOIN fcon.catalog_definition d
        ON d.tenant_id = e.tenant_id AND d.package_version_id = e.package_version_id AND d.entry_id = e.id
    LEFT JOIN LATERAL (
        SELECT jsonb_object_agg(s.setting, s.value) AS chosen FROM fcon.operator_setting s
        WHERE s.tenant_id = %(tenant_id)s AND s.entry_id = e.id AND s.value IS NOT NULL
    ) o ON true
    WHERE e.tenant_id = %(tenant_id)s AND d.tenant_id = %(tenant_id)s AND e.kind = 'route' AND e.is_in_code
        AND (%(id)s::uuid IS NULL OR e.id = %(id)s)
        AND (%(dataset_id)s::uuid IS NULL OR d.definition ->> 'dataset' = (
            SELECT ds.name FROM fcon.catalog_entry ds WHERE ds.tenant_id = %(tenant_id)s AND ds.id = %(dataset_id)s))
    ORDER BY e.id
"""


def routes_of(tx: Transaction, dataset_id: UUID) -> list[Route]:
    """The routes in the code whose current definition names the dataset, in id order."""
    return tx.fetch_all(Route, _ROUTES, {"id": None, "dataset_id": dataset_id})


def route(tx: Transaction, route_id: UUID) -> Route:
    """The route `route_id`; raises `LookupError` when it is not a route in the code."""
    found = tx.fetch_one(Route, _ROUTES, {"id": route_id, "dataset_id": None})
    if found is None:
        raise LookupError(f"no route {route_id} in the code")
    return found
