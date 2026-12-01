"""The only statements that run across tenants (engine-core design decision 2, ADR 0027), by name.

The engine's claim and the sweeper's scans serve every tenant, so they can't be scoped to one.
`Transaction.fetch_across_tenants` runs a statement named here and refuses anything else; each
row it gives carries its tenant, and every later statement runs in a context built from it.
Their callers are in `fcon_server.engine`.
"""

from collections.abc import Mapping
from typing import Literal, LiteralString

type AcrossTenants = Literal["claim"]

# The engine's claim (`fcon_server.engine.claims`): one queued task, locked with SKIP LOCKED so
# two claims never take the same one, set claimed with the caller's new token and a lease by the
# database's clock (ADR 0026). Params: claim_token, lease, now, engine.
_CLAIM = """
    UPDATE fcon.task AS task
    SET state = 'claimed', claim_token = %(claim_token)s, claim_count = task.claim_count + 1,
        lease_ends_at = statement_timestamp() + %(lease)s,
        updated_at = %(now)s, updated_by = %(engine)s, row_version = task.row_version + 1
    FROM (
        SELECT tenant_id, id FROM fcon.task
        WHERE state = 'queued' AND not_before <= statement_timestamp()
        ORDER BY created_at, id
        LIMIT 1
        FOR UPDATE SKIP LOCKED
    ) AS chosen
    WHERE task.tenant_id = chosen.tenant_id AND task.id = chosen.id
    RETURNING task.tenant_id, task.id, task.kind, task.run_id, task.flow_id, task.package_version,
        task.partition_id, task.delivery_id, task.interval_at, task.claim_token, task.claim_count,
        task.lease_ends_at
"""

STATEMENTS: Mapping[AcrossTenants, LiteralString] = {"claim": _CLAIM}
