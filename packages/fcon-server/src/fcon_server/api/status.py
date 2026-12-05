"""An environment's status (server-commands, design decision 6): for `fcon status` and a page to come.

The environment's name and whether it is protected, how many workers are live (heard from within
`GONE_AFTER` by the database's clock, ADR 0029), and each flow the code declares now with its last
run's state and when that run was made. For anyone who may see the overview.
"""

from dataclasses import dataclass
from datetime import datetime

from fcon_server.api.environment import Environment
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Action, Caller, require
from fcon_server.worker.listing import GONE_AFTER


@dataclass(frozen=True)
class FlowStatus:
    """A flow in the code, its last run's state and when that run was made; both None before its first run."""

    name: str
    last_run_state: str | None
    last_run_at: datetime | None


@dataclass(frozen=True)
class Status:
    """An environment's status: its name, whether it is protected, its live workers, and its flows by name."""

    environment: str
    protected: bool
    live_workers: int
    flows: tuple[FlowStatus, ...]


@dataclass(frozen=True)
class _Live:
    """How many workers are live."""

    count: int


_LIVE_WORKERS = """
    SELECT count(*) AS count FROM fcon.worker
    WHERE tenant_id = %(tenant_id)s AND stopped_at IS NULL
        AND last_heard_at >= statement_timestamp() - %(gone_after)s
"""

# Each flow in the code, with its newest run.
_FLOWS = """
    SELECT e.name, last.state AS last_run_state, last.created_at AS last_run_at
    FROM fcon.catalog_entry e
    LEFT JOIN LATERAL (
        SELECT r.state, r.created_at FROM fcon.run r
        WHERE r.tenant_id = %(tenant_id)s AND r.flow_id = e.id
        ORDER BY r.created_at DESC, r.id DESC
        LIMIT 1
    ) last ON true
    WHERE e.tenant_id = %(tenant_id)s AND e.kind = 'flow' AND e.is_in_code
    ORDER BY e.name COLLATE "und-x-icu"
"""


def environment_status(store: Store, caller: Caller, environment: Environment) -> Status:
    """The environment's status; for anyone who may see the overview."""
    require(store, caller, Action.SEE_OVERVIEW)
    with store.transaction(caller.context) as tx:
        [live] = tx.fetch_all(_Live, _LIVE_WORKERS, {"gone_after": GONE_AFTER})
        flows = tx.fetch_all(FlowStatus, _FLOWS)
    return Status(environment.name, environment.protected, live.count, tuple(flows))
