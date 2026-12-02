"""The sweeper's jobs (engine-core tasks 8.1 to 8.3; #42 round 3): the backstops for a worker that died or a wake that was missed.

The scheduler's leader (#44) runs each job now and then. A job scans every tenant through the
store's one way across tenants (`across_tenants`, ADR 0030), then writes each row it found in a
transaction of that row's tenant, so the tenant comes from the job (convention 11). Every write
rechecks what the scan saw, so a job is safe to run twice, or beside a worker. The engine's own
moves: `system:engine`, no audit record; one log line under `fcon.engine` per action, never a token.
"""

import logging
from dataclasses import dataclass, replace
from uuid import UUID

from fcon_server.engine import ENGINE
from fcon_server.engine.runs import finish_run, lock_run, run_held_open
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store, Transaction

logger = logging.getLogger("fcon.engine")

CLAIMS_BEFORE_FAILING = 3  # claims with no recorded end before a task fails (#42 round 3 fix 4)


@dataclass(frozen=True)
class _ExpiredLease:
    """A claimed task whose lease ended, as the scan found it, with the token of its claim."""

    tenant_id: str
    id: UUID
    kind: str
    run_id: UUID | None
    claim_token: UUID


@dataclass(frozen=True)
class _Reclaimed:
    """The task's state after the reclaim."""

    state: str


# Fenced by the scanned token and rechecked as still expired, so a task finished, or claimed
# again, since the scan is left as it is. The claim count is kept: it is what fails a task that
# kills its worker every time.
_RECLAIM = """
    UPDATE fcon.task
    SET state = CASE WHEN claim_count >= %(claims_before_failing)s THEN 'failed' ELSE 'queued' END,
        updated_at = %(now)s, updated_by = %(engine)s, row_version = row_version + 1
    WHERE tenant_id = %(tenant_id)s AND id = %(id)s AND state = 'claimed' AND claim_token = %(claim_token)s
        AND lease_ends_at < statement_timestamp()
    RETURNING state
"""


def reclaim_expired_leases(store: Store, sweeper: Context) -> None:
    """Puts every claimed task whose lease has ended back in the queue, or fails it at its third claim with no end.

    `sweeper` is the sweep's context: the scan runs in it, and each task's reclaim in it with the
    task's tenant. A lost lease spends no try and writes no attempt (#42 round 3).
    """
    with store.transaction(sweeper) as tx:
        leases = tx.fetch_across_tenants(_ExpiredLease, "expired_leases")
    for lease in leases:
        with store.transaction(replace(sweeper, tenant_id=lease.tenant_id)) as tx:
            _reclaim(tx, lease)


def _reclaim(tx: Transaction, lease: _ExpiredLease) -> None:
    """Reclaims one expired lease, its run locked first and finished if the task failed (design decision 5)."""
    run_id = run_held_open(lease.kind, lease.run_id)
    if run_id is not None:
        lock_run(tx, run_id)
    params = {
        "id": lease.id,
        "claim_token": lease.claim_token,
        "claims_before_failing": CLAIMS_BEFORE_FAILING,
        "now": tx.now(),
        "engine": ENGINE,
    }
    reclaimed = tx.fetch_one(_Reclaimed, _RECLAIM, params)
    if reclaimed is None:
        return
    if reclaimed.state == "queued":
        logger.info("tenant %s: %s task %s of run %s: lease expired, queued again", *_named(lease))
        return
    logger.warning(
        "tenant %s: %s task %s of run %s: lease expired, failed after %d claims with no recorded end",
        *_named(lease),
        CLAIMS_BEFORE_FAILING,
    )
    if run_id is not None:
        finish_run(tx, run_id)


def _named(lease: _ExpiredLease) -> tuple[object, ...]:
    """What a log line names of the task: its tenant, kind, id and run; never its token."""
    return (lease.tenant_id, lease.kind, lease.id, lease.run_id)


def catch_missed_wakes(store: Store, sweeper: Context) -> None:
    """Stub."""
