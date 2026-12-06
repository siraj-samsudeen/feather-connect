"""Rows the server's tests make inside a transaction of their own, imported by name (pytest's `pythonpath`).

`a_delivery`: a waiting delivery of a route, dataset and slice of its own, for a deliver task to
name now that a task's delivery is a foreign key (delivery-ledger).
"""

import secrets
from uuid import UUID

from psycopg.types.json import Jsonb

from fcon_server.store.tables import CATALOG_ENTRY, DELIVERY, PACKAGE_VERSION, PARTITION
from fcon_server.store.transaction import Transaction


def a_delivery(tx: Transaction) -> UUID:
    """Adds a package declaring a dataset and a route, a slice of the dataset and a starting delivery; gives its id."""
    package = f"shop-{secrets.token_hex(3)}"
    version = tx.insert(PACKAGE_VERSION, {"package": package, "version": "1.0", "checksum": "0" * 64})
    dataset, route = (
        tx.insert(
            CATALOG_ENTRY,
            {
                "kind": kind,
                "name": f"{package}.{kind}",
                "package": package,
                "package_version_id": version["id"],
                "is_in_code": True,
            },
        )["id"]
        for kind in ("dataset", "route")
    )
    partition = tx.insert(PARTITION, {"dataset_id": dataset, "values": Jsonb({}), "values_key": "{}"})
    delivery = tx.insert(
        DELIVERY,
        {
            "route_id": route,
            "dataset_id": dataset,
            "partition_id": partition["id"],
            "commit_number": 1,
            "kind": "starting",
            "content": "state",
            "state": "waiting",
        },
    )
    return UUID(str(delivery["id"]))
