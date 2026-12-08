"""The scheduler's tick (scheduler design decisions 4 to 6): each scheduled flow's due starts, each decided and recorded.

The leader (`fcon_server.engine.leader`) ticks every few seconds. A tick reads every tenant's
schedule entries (one per flow today; #94 adds slices) through the store's one way across
tenants, then, for each entry, works out its due starts: those after its latest scheduled run,
or after one minute ago for a flow with none, up to now by the application's clock. Each start
is decided in a transaction of its own, in the entry's tenant, that first checks the leader's
term, so a leader whose term has passed writes nothing. A start is skipped, with its reason, or
queued with its plan task, waiting behind the run before it when it has to. The engine's own
work: no audit record (ADR 0030); one log line under `fcon.scheduler` per start.
"""

import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from fcon_server.catalog.known_settings import NONE, Kind, setting_named
from fcon_server.engine.errors import StateMoveError
from fcon_server.engine.leader import check_term
from fcon_server.engine.runs import NewRun, add_run, cancel_run
from fcon_server.engine.schedules import UnreadableScheduleError, starts_between
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.context import Context
from fcon_server.store.errors import StoreError
from fcon_server.store.transaction import Store, Transaction

logger = logging.getLogger("fcon.scheduler")

CATCH_UP_CAP = 1000  # `catch-up: each` runs at most the newest 1,000 missed starts (#42 round 1)
LATE_AFTER = timedelta(minutes=1)  # a start reached later than this after its time was missed
FIRST_LOOK_BACK = timedelta(minutes=1)  # a flow with no scheduled run yet starts from this long ago


@dataclass(frozen=True)
class ScheduleEntry:
    """A flow on the timetable: its tenant, its package version in the catalog, and its chosen settings.

    `chosen` holds the code's values with the operator's over them; a setting neither gives is
    the product's default (`setting`).
    """

    tenant_id: str
    flow_id: UUID
    package_version: str
    chosen: dict[str, str]

    def setting(self, name: str) -> str:
        """The value in force of the flow's setting `name`."""
        return self.chosen.get(name, setting_named(Kind.FLOW, name).default)


@dataclass(frozen=True)
class _Start:
    """One due start: its time, and whether it was missed, the newest missed, or missed past the catch-up cap."""

    at: datetime
    is_late: bool = False
    is_newest_late: bool = False
    is_over_cap: bool = False


@dataclass(frozen=True)
class _Latest:
    """A flow's latest scheduled start, as resuming reads it."""

    scheduled_at: datetime | None


@dataclass(frozen=True)
class _Going:
    """A run of the flow still queued or running, as overlapping reads it."""

    id: UUID
    row_version: int


# The time of the flow's latest scheduled run, whatever its state: where its timetable resumes.
_LATEST = """
    SELECT max(scheduled_at) AS scheduled_at FROM fcon.run
    WHERE tenant_id = %(tenant_id)s AND flow_id = %(flow_id)s AND started_by = 'schedule'
"""

# The flow's runs still queued or running, oldest first; a day's run waits for its close, so never counts.
_GOING = """
    SELECT id, row_version FROM fcon.run
    WHERE tenant_id = %(tenant_id)s AND flow_id = %(flow_id)s AND state IN ('queued', 'running') AND started_by <> 'day'
    ORDER BY created_at, id
"""


def scheduled_entries(tx: Transaction) -> list[ScheduleEntry]:
    """Every tenant's flows in the code whose schedule in force is set, by tenant then flow."""
    return tx.fetch_across_tenants(ScheduleEntry, "scheduled_flows")


def tick(store: Store, scheduler: Context, term: int, *, catch_up_cap: int = CATCH_UP_CAP) -> None:
    """Decides and records every due start of every scheduled flow, in the leader's `term`.

    `scheduler` is the loop's context: the scan runs in it, and each start in it with the entry's
    tenant. An entry whose schedule, time zone or pause can't be read, or whose start fails in
    the store, is logged and left for the next tick. Raises `LostLeadershipError` once another
    server has taken over: nothing more is written.
    """
    with store.transaction(scheduler) as tx:
        now = tx.now()
        entries = scheduled_entries(tx)
    for entry in entries:
        context = replace(scheduler, tenant_id=entry.tenant_id)
        named = f"tenant {entry.tenant_id}: flow {entry.flow_id}"
        try:
            starts = _due_starts(store, context, entry, now, catch_up_cap)
            for start in starts:
                with store.transaction(context) as tx:
                    check_term(tx, term)
                    _decide(tx, entry, start)
        except UnreadableScheduleError as err:
            logger.warning("%s: schedule cannot be read, skipped: %s", named, err)
        except StoreError as err:
            logger.warning("%s: not scheduled, tried again next tick: %s: %s", named, type(err).__name__, err)


def _due_starts(store: Store, context: Context, entry: ScheduleEntry, now: datetime, cap: int) -> list[_Start]:
    """The entry's starts after its latest scheduled run (or one minute ago) up to `now`, oldest first.

    Raises `UnreadableScheduleError` for a schedule, a time zone or a pause's end that can't be read.
    """
    _paused_until(entry)
    with store.transaction(context) as tx:
        latest = tx.fetch_one(_Latest, _LATEST, {"flow_id": entry.flow_id})
    after = latest.scheduled_at if latest is not None and latest.scheduled_at is not None else now - FIRST_LOOK_BACK
    times = list(starts_between(entry.setting("schedule"), entry.setting("time-zone"), after, now))
    late = sum(1 for at in times if now - at > LATE_AFTER)
    return [
        _Start(at, is_late=index < late, is_newest_late=index == late - 1, is_over_cap=index < late - cap)
        for index, at in enumerate(times)
    ]


def _paused_until(entry: ScheduleEntry) -> datetime | None:
    """The end of the flow's pause, or None; raises `UnreadableScheduleError` for one that can't be read."""
    text = entry.setting("paused-until")
    if text == NONE:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise UnreadableScheduleError(f"paused until {text!r}") from None


def _skip_reason(entry: ScheduleEntry, start: _Start) -> str | None:
    """Why the start is skipped by the flow's switch, pause or catch-up (the decision table's first rows), or None."""
    paused_until = _paused_until(entry)
    catch_up = entry.setting("catch-up")
    if entry.setting("on") != "on":
        return "flow switched off"
    if paused_until is not None and paused_until > start.at:
        return "paused"
    if start.is_late and catch_up == "none":
        return "missed while down"
    if start.is_late and catch_up == "latest" and not start.is_newest_late:
        return "caught up as one run"
    if start.is_over_cap and catch_up == "each":
        return "over the catch-up cap"
    return None


def _decide(tx: Transaction, entry: ScheduleEntry, start: _Start) -> None:
    """Records the start as skipped, or queued with its plan task, as the decision table says; logs it.

    A start that has a run already, made by this leader or the one before, is left alone.
    """
    reason = _skip_reason(entry, start)
    going = [] if reason is not None else tx.fetch_all(_Going, _GOING, {"flow_id": entry.flow_id})
    overlap = "queue" if start.is_late and entry.setting("catch-up") == "each" else entry.setting("overlap")
    if going and overlap == "skip":
        reason = "previous run still going"
    run_id = add_run(tx, NewRun(entry.flow_id, "schedule", scheduled_at=start.at, skip_reason=reason))
    if run_id is None:  # pragma: no cover - only a leader before this one, between its last write and the handover
        return
    named = f"tenant {entry.tenant_id}: flow {entry.flow_id}: start at {start.at.isoformat()}"
    if reason is not None:
        logger.info("%s skipped: %s", named, reason)
        return
    must_wait = bool(going) and not (overlap == "cancel" and _cancelled_all(tx, going))
    waiting = "predecessor" if must_wait else None
    add_task(tx, NewTask("plan", entry.flow_id, entry.package_version, run_id=run_id, waiting_reason=waiting))
    logger.info("%s queued%s", named, " behind the run before it" if must_wait else "")


def _cancelled_all(tx: Transaction, going: list[_Going]) -> bool:
    """Cancels each run still going (overlap `cancel`); False when one, started by hand or readiness, can't be."""
    cancelled_all = True
    for run in going:
        try:
            cancel_run(tx, run.id, run.row_version, by_overlap=True)
        except StateMoveError:
            cancelled_all = False
    return cancelled_all
