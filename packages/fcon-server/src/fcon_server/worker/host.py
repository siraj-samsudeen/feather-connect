"""A package host: the child process that runs one package version's code for the worker (ADR 0031).

`python -m fcon_server.worker.host <module>` imports the package's declarations, then answers
the supervisor's lines on standard input (`fcon_server.worker.protocol`): a `read` reads the
dataset's source block by block, as the flow library's engine does, answering a `block` line
each and `done` at the end, or `error` classed as the flow library classes a connector's error
(`Retry` and an unclassed error pass; `Fail` and a mistake in the code last); `stop` ends it.
What a connector logs (`ctx.log`, under `fcon.flow`) is answered as `log` lines; what package
code prints goes to standard error, so to the worker's log. It runs with a
host's environment (`environment.py`): no database address, no secret key.
"""

import logging
import sys
import traceback
from collections.abc import Iterator
from typing import BinaryIO

from fcon_sdk import import_declarations
from fcon_sdk.changes import Fail, Retry
from fcon_sdk.declarations import Dataset
from fcon_sdk.engine.clock import ControlledClock
from fcon_sdk.engine.context import context_for
from fcon_sdk.engine.delivering import PROGRAMMING_ERRORS
from fcon_sdk.values import Partition
from fcon_server.worker.protocol import (
    NOT_STARTED,
    Block,
    Done,
    Error,
    Log,
    Message,
    Read,
    decode_message,
    encode_message,
)


def _error(err: Exception) -> Error:
    """The `error` answer for what the source raised, of the class the flow library gives it."""
    if isinstance(err, Retry | Fail):
        return Error(error_class="passing" if isinstance(err, Retry) else "lasting", message=err.reason)
    error_class = "lasting" if isinstance(err, PROGRAMMING_ERRORS) else "passing"
    return Error(error_class=error_class, message="".join(traceback.format_exception(err)).strip())


def _read(dataset: Dataset, asked: Read) -> Iterator[Message]:
    """The answers to a read of the dataset: a `block` per block of its source until the last, then `done` or `error`."""
    ctx = context_for(dataset.source, dataset.name, ControlledClock(), {}, {})
    partition = Partition(asked.slice_values) if asked.slice_values else None
    count = 0
    try:
        for block in dataset.source.read(ctx, asked.position, partition):
            count += len(block.records)
            yield Block(records=[dict(each) for each in block.records], cursor=block.cursor, position=block.cursor)
            if block.last:
                break
    except Exception as err:  # noqa: BLE001  # every error of the source goes to the supervisor, classed
        yield _error(err)
        return
    yield Done(records=count)


class _LogLines(logging.Handler):
    """Answers each line a connector logs as a `log` line on the host's standard output."""

    def __init__(self, stdout: BinaryIO) -> None:
        super().__init__(logging.INFO)
        self._stdout = stdout

    def emit(self, record: logging.LogRecord) -> None:
        """Writes the record's message as a `log` line."""
        _answer(self._stdout, Log(message=record.getMessage()))


def _answer(stdout: BinaryIO, message: Message) -> None:
    """Writes one answer line to the supervisor at once."""
    stdout.write(encode_message(message))
    stdout.flush()


def main(module: str, stdin: BinaryIO, stdout: BinaryIO) -> int:
    """Serves the package `module` (`serve`) and gives the host's exit code: 0, or `NOT_STARTED` when it can't be loaded.

    Why it can't be loaded (its error, with the traceback) goes to standard error, so to the worker's log.
    """
    try:
        import_declarations(module)
    except Exception:  # noqa: BLE001 - whatever stops package code loading is its host failing to start
        traceback.print_exc()
        return NOT_STARTED
    serve(module, stdin, stdout)
    return 0


def serve(module: str, stdin: BinaryIO, stdout: BinaryIO) -> None:
    """Answers the supervisor's `read` lines on `stdin` with the package `module`'s code, until `stop` or the end of input."""
    datasets = {dataset.name: dataset for dataset in import_declarations(module).datasets}
    flow_log = logging.getLogger("fcon.flow")
    handler = _LogLines(stdout)
    flow_log.addHandler(handler)
    flow_log.setLevel(logging.INFO)
    try:
        for line in stdin:
            asked = decode_message(line)
            if not isinstance(asked, Read):
                return  # a stop: the supervisor sends nothing else
            for answer in _read(datasets[asked.dataset], asked):
                _answer(stdout, answer)
    finally:
        flow_log.removeHandler(handler)


if __name__ == "__main__":  # pragma: no cover  # runs only as the worker's child process, tested through it
    answers = sys.stdout.buffer
    sys.stdout = sys.stderr  # what package code prints goes to the log, never between the answers
    sys.exit(main(sys.argv[1], sys.stdin.buffer, answers))
