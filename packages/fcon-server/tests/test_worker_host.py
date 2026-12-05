"""A package host's main loop (running-work, "Running a read"; ADR 0031).

The host imports the package's declarations, takes `read` lines on its standard input, reads the
dataset's source block by block and answers with a `block` line each, then `done`, or `error`
with the class of the connector's error. These tests run the loop in this process, on pipes of
bytes; the worker's tests run it as the child process it is.
"""

import io
import secrets
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from fcon_server.worker.host import main, serve
from fcon_server.worker.protocol import (
    NOT_STARTED,
    Block,
    Done,
    Error,
    Log,
    Message,
    Read,
    Stop,
    decode_message,
    encode_message,
)

DATASETS = """
import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource

orders = fc.Dataset(
    "orders",
    source=MemorySource([{"id": 1}, {"id": 2}, {"id": 3}], key="id", block_size=2),
    key="id",
    change=fc.Full(),
)
flow = fc.Flow("orders-copy", orders, to=[MemoryDestination("orders-copy-destination")])


class Raising(MemorySource):
    # A source whose read raises the error it was given, after one block.

    def __init__(self, error):
        super().__init__([{"id": 1}], key="id")
        self.error = error

    def read(self, ctx, pos, partition=None):
        yield fc.Block([{"id": 1}], cursor={"offset": 1})
        raise self.error


busy = fc.Dataset("busy", source=Raising(fc.Retry(reason="the shop is busy")), key="id", change=fc.Full())
refused = fc.Dataset("refused", source=Raising(fc.Fail("the sign-in was refused")), key="id", change=fc.Full())
mistaken = fc.Dataset("mistaken", source=Raising(KeyError("total")), key="id", change=fc.Full())
broken = fc.Dataset("broken", source=Raising(OSError("the line dropped")), key="id", change=fc.Full())


class Chatty(MemorySource):
    # A source that logs a line as it reads.

    def read(self, ctx, pos, partition=None):
        ctx.log.info("reading %d records", len(self.records))
        yield from super().read(ctx, pos, partition)


class Endless(MemorySource):
    # A source whose read ends without a last block: an incomplete read.

    def read(self, ctx, pos, partition=None):
        yield fc.Block([{"id": 1}], cursor={"offset": 1})


unfinished = fc.Dataset("unfinished", source=Endless([], key="id"), key="id", change=fc.Full())
chatty = fc.Dataset("chatty", source=Chatty([{"id": 1}], key="id"), key="id", change=fc.Full())
"""


@pytest.fixture
def package(tmp_path: Path) -> Iterator[str]:
    """A package of a name of its own on the path, its datasets module written from `DATASETS`; its module's name."""
    module = f"orders_{secrets.token_hex(3)}"
    (tmp_path / module).mkdir()
    (tmp_path / module / "__init__.py").write_text('"""A test package."""\n', encoding="utf-8")
    (tmp_path / module / "datasets.py").write_text(DATASETS, encoding="utf-8")
    sys.path.insert(0, str(tmp_path))
    yield module
    sys.path.remove(str(tmp_path))
    for name in [each for each in sys.modules if each.startswith(module)]:
        del sys.modules[name]


def answers(module: str, *asked: Message) -> list[Message]:
    """What the host answers to the `asked` lines, read from its standard output."""
    stdin = io.BytesIO(b"".join(encode_message(each) for each in asked))
    stdout = io.BytesIO()
    serve(module, stdin, stdout)
    return [decode_message(line) for line in stdout.getvalue().splitlines()]


def test_a_read_answers_a_block_at_a_time_then_done(package: str):
    read = Read(dataset="orders", slice_values={}, position=None, block_size=2)

    assert answers(package, read, Stop()) == [
        Block(records=[{"id": 1}, {"id": 2}], cursor={"offset": 2}, position={"offset": 2}),
        Block(records=[{"id": 3}], cursor={"offset": 3}, position={"offset": 3}),
        Done(records=3),
    ]


@pytest.mark.parametrize(
    ("dataset", "error_class", "says"),
    [
        ("busy", "passing", "the shop is busy"),  # Retry
        ("refused", "lasting", "the sign-in was refused"),  # Fail
        ("mistaken", "lasting", "KeyError: 'total'"),  # a mistake in the code
        ("broken", "passing", "OSError: the line dropped"),  # any other error
    ],
)
def test_a_failed_read_answers_an_error_of_the_connectors_class(
    package: str, dataset: str, error_class: str, says: str
):
    read = Read(dataset=dataset, slice_values={}, position=None, block_size=2)

    *blocks, last = answers(package, read, Stop())

    assert len(blocks) == 1
    assert isinstance(last, Error)
    assert last.error_class == error_class
    assert says in last.message


def test_what_a_connector_logs_is_answered_as_a_log_line(package: str):
    read = Read(dataset="chatty", slice_values={}, position=None, block_size=2)

    assert answers(package, read, Stop()) == [
        Log(message="reading 1 records"),
        Block(records=[{"id": 1}], cursor={"offset": 1}, position={"offset": 1}),
        Done(records=1),
    ]


def test_a_read_that_ends_without_its_last_block_is_done_with_what_it_read(package: str):
    read = Read(dataset="unfinished", slice_values={}, position=None, block_size=2)

    assert answers(package, read, Stop()) == [
        Block(records=[{"id": 1}], cursor={"offset": 1}, position={"offset": 1}),
        Done(records=1),
    ]


def test_a_host_whose_input_ends_leaves_as_if_asked_to_stop(package: str):
    read = Read(dataset="orders", slice_values={}, position=None, block_size=2)

    assert answers(package, read)[-1] == Done(records=3)


def test_a_host_whose_package_loads_serves_until_its_input_ends(package: str):
    stdout = io.BytesIO()

    code = main(package, io.BytesIO(encode_message(Stop())), stdout)

    assert (code, stdout.getvalue()) == (0, b"")


def test_a_host_whose_package_fails_to_load_ends_as_not_started_saying_why(
    package: str, capsys: pytest.CaptureFixture[str]
):
    module = f"{package}_missing"

    code = main(module, io.BytesIO(), io.BytesIO())

    assert code == NOT_STARTED
    assert module in capsys.readouterr().err
