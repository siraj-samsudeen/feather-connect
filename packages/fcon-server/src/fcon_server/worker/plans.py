"""A plan task's effect, run by a worker's supervisor (engine-tasks, decision 3): what its run reads and seals.

Right after the claim the run is started (queued to running), in a transaction of its own. Then,
in one transaction: the flow's dataset at the task's package version, its one slice ("All",
values `{}`), a read task and a seal task of that slice, and the plan ended done. A `Full()`
dataset's read is complete and a `Cursor()` one's changes-only, as the read task decides; an
event-fed dataset plans no read (its seals come with events, #37). A dataset split into slices
fails the plan with a lasting error, and so its run (the owner's answer A to question 1 on #82;
issue 94 plans such datasets). The plan's end is fenced by its token: a lost lease writes nothing.
"""

from uuid import UUID

from fcon_server.data.partitions import ensure_partition
from fcon_server.engine.attempts import LastingError, fail, finish, finish_cancelled
from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.errors import LeaseLostError, StateMoveError
from fcon_server.engine.runs import start_run
from fcon_server.engine.tasks import NewTask, add_seal_task, add_task
from fcon_server.store.context import Context
from fcon_server.store.errors import StoreError
from fcon_server.store.transaction import Store, Transaction
from fcon_server.worker.definitions import change_kind, dataset_of, flow_dataset_of
from fcon_server.worker.reads import RunningTask
from fcon_server.worker.supervised import limit_time, log_ended, retry_after

SLICED = "planning a dataset split into slices is not built yet (issue 94)"


def run_plan(store: Store, context: Context, task: RunningTask, time_limit_s: float) -> None:
    """Runs the claimed plan task in the task's tenant, each transaction held to `time_limit_s`, and ends it.

    A run cancelled meanwhile ends the plan cancelled; a database error, or a statement over the
    time limit, tries it again later. Raises `LeaseLostError` when the claim's token is no longer
    the task's: nothing of the plan is written.
    """
    claimed = task.claimed
    try:
        with store.transaction(context) as tx:
            limit_time(tx, time_limit_s)
            start_run(tx, _run_of(claimed))
        with store.transaction(context) as tx:
            limit_time(tx, time_limit_s)
            ended = _plan(tx, claimed)
    except LeaseLostError:
        raise
    except StateMoveError:  # its run ended (cancelled) since the claim: it takes no tasks
        with store.transaction(context) as tx:
            finish_cancelled(tx, claimed)
        ended = "cancelled"
    except StoreError as err:
        ended = retry_after(store, context, task, err)
    log_ended(claimed, ended)


def _run_of(claimed: ClaimedTask) -> UUID:
    """The plan task's run: every plan task has one."""
    assert claimed.run_id is not None  # noqa: S101 - a plan task is added to its run (engine-core, decision 4)
    return claimed.run_id


def _plan(tx: Transaction, claimed: ClaimedTask) -> str:
    """The plan's effect and its end, in the caller's transaction; gives the state the plan ended in."""
    found = flow_dataset_of(tx, claimed)
    dataset = dataset_of(found.dataset_id, found.definition, found.package_version_id)
    if change_kind(found.definition) == "events":  # split by its key's hash, but its seals come with events (#37)
        finish(tx, claimed)
        return "done"
    if dataset.scheme.fields:
        fail(tx, claimed, LastingError(SLICED))
        return "failed"
    partition = ensure_partition(tx, dataset.id, dataset.scheme, {})
    run_id = _run_of(claimed)
    add_task(tx, NewTask("read", claimed.flow_id, claimed.package_version, run_id, partition.id))
    add_seal_task(tx, NewTask("seal", claimed.flow_id, claimed.package_version, run_id, partition.id))
    finish(tx, claimed)
    return "done"
