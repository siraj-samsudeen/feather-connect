"""The store's one way across tenants (engine-core design decision 2, ADR 0027).

`tx.fetch_across_tenants` runs only the engine's claim and the sweeper's scans, named; any other
statement is refused, so no other code reads across tenants through it.
"""

import pytest

from fcon_server.store.context import Context
from fcon_server.store.errors import UnscopedQueryError
from fcon_server.store.transaction import Store

pytestmark = pytest.mark.database


class TenantId:
    tenant_id: str


@pytest.mark.parametrize(
    "statement",
    ["SELECT tenant_id FROM fcon.user", "DELETE FROM fcon.task", "", "Claim"],
    ids=repr,
)
def test_a_statement_other_than_the_engines_claim_and_scans_is_refused(
    store: Store, tenant: Context, statement: str
):
    with store.transaction(tenant) as tx, pytest.raises(UnscopedQueryError):
        tx.fetch_across_tenants(TenantId, statement)  # pyright: ignore[reportArgumentType]
