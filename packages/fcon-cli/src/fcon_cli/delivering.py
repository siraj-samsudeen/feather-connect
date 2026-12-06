"""`fcon data deliver <route>`: a developer's stand-in for the deliver task (#82), from the command line.

It loads the project's declarations as `fcon run` does, takes the route's destination, and works
every delivery of the route that may start, oldest first (one another sender holds is waited for until
its lease passes: a sender killed part-way leaves it so), after releasing the route's children
whose parent arrived and setting aside those past the route's `parent-wait-limit`. For each block
not done: it records the block as started, asks a "search_first" destination's `find()` about the
changes an earlier attempt may have sent, writes the rest (or reverses them, for a delivery being
reversed) while a timer on a connection of its own renews the attempt's lease, then records the
answers. A passing error (a `Retry`, a connection's, the database busy or unreachable, or a row changed
meanwhile) counts as a try and leaves the delivery applying for the next run;
`fc.Fail` or any other error fails it. Every stored text is cleaned of the project's secret values.

The database's address leaves the environment before package code is imported (convention 16).
"""

import logging
import os
import threading
import time
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO
from uuid import UUID

import psycopg

from fcon_cli import problems
from fcon_cli.data import ACTOR, printable
from fcon_cli.problems import ProblemError
from fcon_cli.project.declared_checks import secret_names
from fcon_cli.project.findings import Report, UsedWronglyError
from fcon_cli.project.layout import Project, importing, load, require_root, run_values, secret_values
from fcon_cli.services import open_store
from fcon_cli.settings import DatabaseSettings
from fcon_sdk import Destination, FlowCodeError, import_declarations
from fcon_sdk.boundary.secrets import Redactor
from fcon_sdk.changes import BlockKind, Change, ChangeBlock, Fail, Outcomes, Retry
from fcon_sdk.core.keys import block_key, idem_key
from fcon_sdk.core.sending import find_before_write, outcomes_or_retry
from fcon_sdk.settings import Settings
from fcon_sdk.values import Partition
from fcon_server.data.snapshot import SnapshotError
from fcon_server.delivery import ledger, listing, operating, order, parents, recording, sending
from fcon_server.delivery.ledger import Delivery, DeliveryState, StateMoveError
from fcon_server.delivery.order import LEASE, Started
from fcon_server.delivery.recording import Answer, ErrorKind
from fcon_server.store.context import Context
from fcon_server.store.errors import BusyError, ChangedBySomeoneElseError
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store, Transaction
from fcon_server.users.tenant import request_tenant

DATABASE_SETTINGS = "FCON_DATABASE"  # the settings that leave the environment before package code is imported
SOME_FAILED = 1  # the exit code when a delivery failed


class DestinationContext:
    """The `ctx` a destination's call gets: its settings in force, a logger by the route's name, the clock."""

    def __init__(self, settings: Settings | None, name: str) -> None:
        self.settings = settings
        self.log = logging.getLogger(f"fcon.flow.{name}")
        self.cancelled = False

    def clock(self) -> datetime:
        """The time now, in UTC."""
        return datetime.now(UTC)


@dataclass(frozen=True)
class Sender:
    """What sends the route's blocks: its destination, the destination's context, and the masker of secrets."""

    destination: Destination
    ctx: DestinationContext
    mask: Redactor


@dataclass(frozen=True)
class Session:
    """A run of `fcon data deliver`: the store, the command's context, and the route's sender."""

    store: Store
    context: Context
    sender: Sender


def _context() -> Context:
    """The command's context: `system:fcon-data` in the request's tenant."""
    return Context(tenant_id=request_tenant(), actor=ACTOR, request_id=f"cli-{new_id()}")


def _forget_database(environ: MutableMapping[str, str]) -> None:
    """Takes the database's settings out of the environment, so package code never reads them."""
    for name in [each for each in environ if each.startswith(DATABASE_SETTINGS)]:
        del environ[name]


def load_sender(folder: Path, name: str, environ: Mapping[str, str]) -> Sender:
    """The sender of the route `name` (in full) declared by the project in `folder`.

    Raises `ProblemError` when the project cannot be loaded or declares no such route.
    """
    report = Report("deliver")
    try:
        project = load(require_root(folder), report)
    except UsedWronglyError as err:
        raise ProblemError(problems.project_not_loaded(str(folder), err.finding.message)) from None
    if not report.ok or not project.package:
        reason = "; ".join(finding.message for finding in report.findings) or "it names no package"
        raise ProblemError(problems.project_not_loaded(str(folder), reason))
    try:
        with importing(project):
            declared = import_declarations(project.module)
    except FlowCodeError as err:
        raise ProblemError(problems.project_not_loaded(str(folder), err.message)) from None
    found = next((each for each in declared.routes if f"{project.package}.{each.local_name}" == name), None)
    if found is None:
        raise ProblemError(problems.route_not_in_project(name, str(folder)))
    return _sender(project, found.local_name, found.destination, environ)


def _sender(project: Project, local: str, destination: Destination, environ: Mapping[str, str]) -> Sender:
    """The sender of the destination, its settings resolved as `fcon run` resolves them."""
    secrets = secret_values(secret_names(destination), project, environ)
    settings = None
    if destination.settings is not None:
        resolved = destination.settings.resolve(project=run_values(project).get(local, {}), secrets=secrets)
        settings = resolved.values
    return Sender(destination, DestinationContext(settings, local), Redactor(secrets.values()))


def deliver(settings: DatabaseSettings, name: str, folder: Path, out: TextIO) -> int:
    """`fcon data deliver <route> --project <folder>`: works the route's deliveries; gives the exit code.

    0 when nothing failed, 1 when a delivery failed. Raises `ProblemError` for a route the
    catalog or the project does not have.
    """
    printable(out)
    store = open_store(settings)
    context = _context()
    with store.transaction(context) as tx:
        try:
            route_id = listing.route_id(tx, name)
        except LookupError:
            raise ProblemError(problems.no_such_route(name)) from None
    _forget_database(os.environ)
    sender = load_sender(folder, name, os.environ)
    with store.transaction(context) as tx:
        parents.expire_waiting_children(tx, route_id)
        parents.release_ready_children(tx, route_id)
        found = order.startable(tx, route_id)
    failed = False
    for delivery_id in found:
        answer = _start(store, context, delivery_id, out)
        if not isinstance(answer, Started):
            continue
        delivery, state = work(Session(store, context, sender), answer)
        print(f"{delivery.kind} delivery {delivery.id}, commit {delivery.commit_number}: {state}", file=out)
        failed = failed or state == "failed"
    return SOME_FAILED if failed else 0


def _start(store: Store, context: Context, delivery_id: UUID, out: TextIO) -> object:
    """Starts the delivery; one another sender holds is waited for until its lease passes, as after a crash.

    One another runner finished since it was listed gives None; one whose slice can no longer be
    read is said on `out` and gives None: the route's other deliveries are worked all the same.
    """
    deadline = time.monotonic() + LEASE.total_seconds() * 2
    while True:
        try:
            with store.transaction(context) as tx:
                answer = order.start(tx, delivery_id)
        except StateMoveError:
            return None
        except SnapshotError as err:
            print(f"delivery {delivery_id}: {err}", file=out)
            return None
        if not isinstance(answer, order.BeingDelivered) or time.monotonic() > deadline:
            return answer
        time.sleep(LEASE.total_seconds() / 10)


def work(session: Session, attempt: Started) -> tuple[Delivery, DeliveryState]:
    """Sends the started delivery's blocks not done and finishes it, or records why it stopped; gives its state."""
    store, context = session.store, session.context
    with store.transaction(context) as tx:
        delivery = ledger.read(tx, attempt.delivery_id)
    try:
        with store.transaction(context) as tx:
            blocks = sending.blocks_to_send(tx, attempt)
        for block in blocks:
            send_block(session, attempt, block)
        with store.transaction(context) as tx:
            if delivery.state == "reversing":
                operating.end_reverse(tx, attempt)
            else:
                recording.finish(tx, attempt)
            return delivery, ledger.read(tx, delivery.id).state
    except sending.LeaseLostError:
        return delivery, "applying"
    except (Retry, OSError, BusyError, ChangedBySomeoneElseError, psycopg.OperationalError) as err:
        return delivery, _fail(session, attempt, "passing", _reason(err))
    except Exception as err:  # noqa: BLE001 - any error of the destination's is a lasting one, said in the ledger
        return delivery, _fail(session, attempt, "lasting", _reason(err))


DATABASE_TROUBLE = "the database was busy or unreachable"  # never the driver's text, which names its address


def _reason(err: BaseException) -> str:
    """What an error says: a `Fail`'s or `Retry`'s reason, else its text, else its class; the database's, fixed."""
    if isinstance(err, psycopg.OperationalError):
        return DATABASE_TROUBLE
    reason = err.reason if isinstance(err, (Fail, Retry)) else str(err)
    return reason or type(err).__name__


def _fail(session: Session, attempt: Started, kind: ErrorKind, reason: str) -> DeliveryState:
    """Records the attempt's error, cleaned of secrets; gives the delivery's state after it.

    An attempt whose lease was lost meanwhile (its block ran past the route's time-limit) records
    nothing: the delivery stays applying, for the next run to find.
    """
    try:
        with session.store.transaction(session.context) as tx:
            return recording.fail(tx, attempt, kind, reason, mask=session.sender.mask.text)
    except sending.LeaseLostError:
        return "applying"


@dataclass(frozen=True)
class _Partition:
    """A slice's values and bounds."""

    values: dict[str, object]
    starts_at: datetime | None
    ends_at: datetime | None


_PARTITION = """
    SELECT "values", starts_at, ends_at FROM fcon.partition WHERE tenant_id = %(tenant_id)s AND id = %(id)s
"""


def _block_kind(delivery: Delivery) -> BlockKind:
    """What the destination is told the block is: a route's starting state, a slice's whole state, or changes."""
    if delivery.kind == "starting":
        return "starting"
    return "complete" if delivery.content == "state" else "changes"


def _sdk_block(
    tx: Transaction, delivery: Delivery, number: int, maybe_sent: bool, changes: list[sending.Change]
) -> ChangeBlock:
    """The block as the destination gets it: its key, its slice, and each change with its keys and known ids."""
    found = tx.fetch_one(_Partition, _PARTITION, {"id": delivery.partition_id})
    if found is None:  # pragma: no cover - a delivery's slice is kept while the delivery is
        raise LookupError(delivery.partition_id)
    key = block_key(str(delivery.id), number)
    known = {key: sending.stored_pieces(tx, delivery.route_id, key) for key in {change.key for change in changes}}
    sent = tuple(
        Change(
            change.change_id,
            change.op,
            change.key,
            None if change.op == "delete" else change.fields,
            idem_key(key, change.change_id),
            known[change.key],
            maybe_sent,
        )
        for change in changes
    )
    partition = Partition(found.values, found.starts_at, found.ends_at)  # type: ignore[arg-type]
    return ChangeBlock(str(delivery.id), number, partition, _block_kind(delivery), key, sent)


class _KeptAlive:
    """While a block is in flight, a timer renews the attempt's lease every third of it, on its own connection."""

    def __init__(self, store: Store, context: Context, attempt: Started) -> None:
        self._stop = threading.Event()
        self._started_at = datetime.now(UTC)
        self._thread = threading.Thread(target=self._renew, args=(store, context, attempt), daemon=True)

    def _renew(self, store: Store, context: Context, attempt: Started) -> None:
        while not self._stop.wait(LEASE.total_seconds() / 3):
            try:
                if not sending.keep_alive(store, context, attempt, self._started_at):
                    return
            except BusyError, psycopg.OperationalError:  # the database was busy or out of reach: next tick
                continue

    def __enter__(self) -> None:
        self._thread.start()

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()


def send_block(session: Session, attempt: Started, block: sending.BlockToSend) -> None:
    """Sends one block: started, its children split out, found or written (or reversed), then recorded done."""
    store, context, sender = session.store, session.context, session.sender
    with store.transaction(context) as tx:
        delivery = ledger.read(tx, attempt.delivery_id)
        sending.mark_block_started(tx, attempt, block.number)
        of = sending.block_changes(tx, attempt, block.number)
        reversing = delivery.state == "reversing"
        changes = of.changes if reversing else parents.split_children(tx, attempt, of.changes)
        to_send = _sdk_block(tx, delivery, block.number, block.maybe_sent, changes)
    outcomes = Outcomes()
    if to_send.changes:
        with _KeptAlive(store, context, attempt):
            outcomes = _sent(sender, to_send, reversing=reversing)
    if reversing:  # a reverse records no block: it is sent whole again when cut short
        return
    answers = [_answer(change, outcomes) for change in changes]
    with store.transaction(context) as tx:
        recording.block_done(tx, attempt, block.number, answers, replaced_before=of.replaced, mask=sender.mask.text)


def _sent(sender: Sender, block: ChangeBlock, *, reversing: bool) -> Outcomes:
    """The destination's outcomes for the block: found for maybe-sent changes, else written; or all reversed.

    A reverse never asks `find()`: what it would find is what the delivery wrote, still to be undone.
    """
    destination, ctx = sender.destination, sender.ctx
    if reversing:
        return outcomes_or_retry(block, destination.reverse(ctx, block))
    found, rest = find_before_write(destination, ctx, block)
    if not rest.changes:
        return found
    return Outcomes({**found, **outcomes_or_retry(rest, destination.write(ctx, rest))})


def _answer(change: sending.Change, outcomes: Outcomes) -> Answer:
    """The answer to the change, as the destination gave it."""
    outcome = outcomes[change.change_id]
    return Answer.to(change, outcome.status, dest_id=outcome.dest_id, reason=outcome.reason)
