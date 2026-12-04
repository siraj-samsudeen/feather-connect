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

from fcon_server.worker.host import serve
from fcon_server.worker.protocol import Block, Done, Message, Read, Stop, decode_message, encode_message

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
