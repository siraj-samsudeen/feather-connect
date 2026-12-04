"""The package host: a process that runs only a package's code, one task at a time, for its supervisor (#42 point 6; R2.17).

It is started as `python -m fcon_sdk.boundary` with no database address and no server secret in
its environment, and speaks frames on its standard input and output; at start it keeps a private
copy of its output for the frames and points file descriptor 1 at standard error, so anything
the package prints cannot corrupt them (host-boundary decision 2).

For a `read` task it imports the package, refuses a contract it does not support, resolves the
source's settings with the secrets handed over, and reads. Each block's records go through the
dataset transforms and the shape check (an invalid record is marked with its reason, not dropped,
#49 round 5), are masked of the task's secrets and sent beside their source keys (round 6); then
the host waits for the supervisor's answer before reading on (decision 3). It ends the task with
an `end` frame saying how (decision 7), or a `crash` frame when it runs out of memory.
"""

import os
import sys
import traceback
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import IO, cast

from fcon_sdk.boundary.blocks import CrossingRecord, encode_block
from fcon_sdk.boundary.context import HostContext, Wire, cut, masked_record
from fcon_sdk.boundary.frames import BLOCK_CAP, ProtocolError, read_frame
from fcon_sdk.boundary.secrets import Redactor
from fcon_sdk.changes import Block, Fail, Record, Retry, SourceChange
from fcon_sdk.contract import check_contract
from fcon_sdk.core.shape import invalid_reasons
from fcon_sdk.declarations import Dataset
from fcon_sdk.engine.delivering import PROGRAMMING_ERRORS
from fcon_sdk.engine.reading import transformed
from fcon_sdk.errors import FlowCodeError
from fcon_sdk.reading import import_declarations
from fcon_sdk.settings import Settings
from fcon_sdk.values import JsonValue, Partition, Position

OUT_OF_MEMORY_EXIT = 3  # the host's exit status after it reported running out of memory


@dataclass(frozen=True)
class ReadTask:
    """A `read` task as the supervisor sends it: whose package, which dataset, from where, with what settings and secrets."""

    package: str
    contract: int
    modules: tuple[str, ...]
    dataset: str
    position: Position
    partition: Partition | None
    settings: Mapping[str, Mapping[str, object]]  # by layer: "project", "environment"
    secrets: Mapping[str, str]
    block_cap: int

    @classmethod
    def from_header(cls, header: Mapping[str, JsonValue]) -> ReadTask:
        """The task a `read` frame's header describes."""
        spelled = cast(dict[str, JsonValue] | None, header.get("partition"))
        partition = None
        if spelled is not None:
            starts, ends = (cast(str | None, spelled.get(name)) for name in ("starts_at", "ends_at"))
            partition = Partition(
                cast(dict[str, JsonValue], spelled["values"]),
                None if starts is None else datetime.fromisoformat(starts),
                None if ends is None else datetime.fromisoformat(ends),
            )
        return cls(
            package=cast(str, header["package"]),
            contract=cast(int, header["contract"]),
            modules=tuple(cast(list[str], header["modules"])),
            dataset=cast(str, header["dataset"]),
            position=header.get("position"),
            partition=partition,
            settings=cast(dict[str, dict[str, object]], header.get("settings") or {}),
            secrets=cast(dict[str, str], header.get("secrets") or {}),
            block_cap=cast(int, header.get("block_cap") or BLOCK_CAP),
        )


def _crossing(dataset: Dataset, record: Record, ctx: HostContext) -> CrossingRecord | None:
    """A record read, after the dataset transforms and the shape check: None when a transform skips it.

    A record without its key, one a transform could not take, and one that fails the shape cross
    with the reason, for the supervisor to set aside.
    """
    if record.get(dataset.key_field) is None:
        return CrossingRecord("", record, f"the record has no {dataset.key_field}, the dataset's key")
    change = SourceChange(str(record[dataset.key_field]), record)
    for transform in dataset.transforms:
        outcome = transformed(change, transform, ctx)
        if outcome is None:
            return None
        if isinstance(outcome, str):
            return CrossingRecord(change.key, record, outcome)
        change = outcome
    shape = dataset.declared_shape
    reasons = [] if shape is None else invalid_reasons(shape, change.record)
    if reasons and dataset.on_invalid == "fail_version":
        raise Fail(f"the shape check failed the read: record {change.key}: {'; '.join(reasons)}")
    return CrossingRecord(change.key, change.record, "; ".join(reasons) or None)


def _block_body(dataset: Dataset, block: Block, ctx: HostContext, redactor: Redactor) -> bytes:
    """The block's records as they cross: transformed, checked, masked of the task's secrets.

    Raises `Fail` for a body over the cap, naming the fix.
    """
    crossing = [each for record in block.records if (each := _crossing(dataset, record, ctx)) is not None]
    return encode_block([masked_record(redactor, each) for each in crossing])


def _read(task: ReadTask, dataset: Dataset, ctx: HostContext, wire: Wire) -> dict[str, object] | None:
    """Reads the dataset block by block, waiting for the supervisor's answer after each.

    Gives the `end` frame's fields, or None when the supervisor said `stop`. Raises what the
    source or the transforms raise, and `ProtocolError` for an answer that is neither.
    """
    blocks: Iterator[Block] = dataset.source.read(ctx, task.position, task.partition)
    try:
        for block in blocks:
            body = _block_body(dataset, block, ctx, wire.redactor)
            if len(body) > task.block_cap:
                raise Fail(f"a block of {len(body)} bytes is over the cap of {task.block_cap}: yield smaller blocks")
            calls = ctx.http.take_calls()
            wire.send(
                "block",
                body,
                cursor=block.cursor,
                deletes=len(block.deletes),  # a count: the supervisor cannot store them yet (#53)
                last=block.last,
                read=len(block.records),
                calls=calls,
            )
            answer = wire.receive()
            if answer.type == "stop":
                return None
            if answer.type != "ack":
                raise ProtocolError(f"a block was answered with {answer.type}")
            ctx.next_block()
            if answer.header.get("cancel") is True:
                ctx.cancelled = True
                return {"outcome": "cancelled", "complete": False}
            if block.last:
                return {"outcome": "done", "complete": True}
        return {"outcome": "done", "complete": False}
    finally:
        close = getattr(blocks, "close", None)
        if close is not None:
            close()


def _dataset(task: ReadTask) -> Dataset:
    """The task's dataset, from the package's declarations; raises `FlowCodeError` when it is not declared."""
    check_contract(task.package, task.contract)
    found = next((each for each in import_declarations(*task.modules).datasets if each.name == task.dataset), None)
    if found is None:
        raise FlowCodeError(
            "dataset-not-declared",
            task.package,
            f"the package declares no dataset {task.dataset}",
            "Install the package version that declares it.",
        )
    return found


def _settings(task: ReadTask, dataset: Dataset) -> Settings | None:
    """The source's settings in force for this task: the claim's values and the handed-over secrets."""
    settings_class = dataset.source.settings
    if settings_class is None:
        return None
    return settings_class.resolve(
        project=task.settings.get("project", {}),
        environment=cast(Mapping[str, str], task.settings.get("environment", {})),
        secrets=task.secrets,
    ).values


def _run_read(task: ReadTask, wire: Wire) -> dict[str, object] | None:
    """Runs the read task and gives how it ended, as the `end` frame's fields; None when stopped.

    Raises `ProtocolError` when the supervisor breaks the protocol, and `MemoryError`.
    """
    try:
        dataset = _dataset(task)
        with HostContext(_settings(task, dataset), dataset.name, wire) as ctx:
            ending = _read(task, dataset, ctx, wire)
            return None if ending is None else ending | {"calls": ctx.http.take_calls()}
    except ProtocolError, MemoryError:
        raise
    except Retry as err:
        wait = None if err.after is None else err.after.total_seconds()
        return {"outcome": "passing", "reason": err.reason or "the source asked to try again", "retry_after_s": wait}
    except Fail as err:
        return {"outcome": "lasting", "reason": err.reason}
    except FlowCodeError as err:
        return {"outcome": "lasting", "reason": f"{err.code}: {err}"}
    except PROGRAMMING_ERRORS as err:
        return {"outcome": "lasting", "reason": "".join(traceback.format_exception(err)).strip()}
    except Exception as err:  # noqa: BLE001  # an unclassified error is a passing one (#49 round 2 fix 1)
        return {"outcome": "passing", "reason": "".join(traceback.format_exception(err)).strip()}


def serve(incoming: IO[bytes], outgoing: IO[bytes]) -> None:
    """Serves `read` tasks one after another until the supervisor closes the wire.

    Raises `ProtocolError` for a frame that is not a task or an answer it expects, and
    `SystemExit` after reporting that it ran out of memory.
    """
    wire = Wire(incoming, outgoing)
    while (frame := read_frame(incoming)) is not None:
        if frame.type != "read":
            raise ProtocolError(f"the host was asked for {frame.type}, not a task")
        task = ReadTask.from_header(frame.header)
        wire.body_cap, wire.redactor = task.block_cap, Redactor(task.secrets.values())
        try:
            ending = _run_read(task, wire)
            if ending is not None:
                reason = ending.get("reason")
                wire.send("end", **ending | ({} if reason is None else {"reason": cut(str(reason))}))
        except MemoryError:
            wire.send("crash", kind="out_of_memory")
            raise SystemExit(OUT_OF_MEMORY_EXIT) from None
        finally:
            wire.redactor = Redactor()


def main() -> None:
    """Runs the host on its standard input and output, with file descriptor 1 moved to standard error."""
    frames = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    serve(sys.stdin.buffer, frames)
