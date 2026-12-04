"""A package host: the child process that runs one package version's code for the worker (ADR 0031).

`python -m fcon_server.worker.host <module>` imports the package's declarations, then answers
the supervisor's lines on standard input (`fcon_server.worker.protocol`): a `read` reads the
dataset's source block by block, as the flow library's engine does, answering a `block` line
each and `done` at the end; `stop` ends it. It runs with a host's environment (`environment.py`):
no database address, no secret key.
"""

import sys
from collections.abc import Iterator
from typing import BinaryIO

from fcon_sdk import import_declarations
from fcon_sdk.declarations import Dataset
from fcon_sdk.engine.clock import ControlledClock
from fcon_sdk.engine.context import context_for
from fcon_sdk.values import Partition
from fcon_server.worker.protocol import Block, Done, Message, Read, Stop, decode_message, encode_message


def _read(dataset: Dataset, asked: Read) -> Iterator[Message]:
    """The answers to a read of the dataset: a `block` per block of its source until the last, then `done`."""
    ctx = context_for(dataset.source, dataset.name, ControlledClock(), {}, {})
    partition = Partition(asked.slice_values) if asked.slice_values else None
    count = 0
    for block in dataset.source.read(ctx, asked.position, partition):
        count += len(block.records)
        yield Block(records=[dict(each) for each in block.records], cursor=block.cursor, position=block.cursor)
        if block.last:
            break
    yield Done(records=count)


def serve(module: str, stdin: BinaryIO, stdout: BinaryIO) -> None:
    """Answers the supervisor's lines on `stdin` with the package `module`'s code, until `stop` or the end of input."""
    datasets = {dataset.name: dataset for dataset in import_declarations(module).datasets}
    for line in stdin:
        asked = decode_message(line)
        if isinstance(asked, Stop):
            return
        if isinstance(asked, Read):
            for answer in _read(datasets[asked.dataset], asked):
                stdout.write(encode_message(answer))
                stdout.flush()


if __name__ == "__main__":  # pragma: no cover  # runs only as the worker's child process, tested through it
    serve(sys.argv[1], sys.stdin.buffer, sys.stdout.buffer)
