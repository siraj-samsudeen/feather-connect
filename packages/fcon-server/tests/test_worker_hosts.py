"""A package host as the worker runs it: a child process of its own, talked to in lines (ADR 0031).

The host is started with a host's environment and the package's `src` folder on its path, in a
process group of its own so a stop signal sent to the worker's group lets the current read finish.
"""

import secrets
from pathlib import Path

from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.hosts import HostedCode, start_host
from fcon_server.worker.protocol import Block, Done, Read

DATASETS = """
import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource

orders = fc.Dataset("orders", source=MemorySource([{"id": 1}], key="id"), key="id", change=fc.Full())
flow = fc.Flow("orders-copy", orders, to=[MemoryDestination("orders-copy-destination")])
"""


def hosted_code(folder: Path, code: str = DATASETS) -> HostedCode:
    """The package orders 1.0 written under `folder` from `code`, in a module of a name of its own, as the worker hosts it."""
    module = f"orders_{secrets.token_hex(3)}"
    source = folder / "src"
    (source / module).mkdir(parents=True)
    (source / module / "__init__.py").write_text('"""A test package."""\n', encoding="utf-8")
    (source / module / "datasets.py").write_text(code, encoding="utf-8")
    return HostedCode(Hosted("orders", "1.0"), source, module)


def test_a_started_host_answers_a_read_and_leaves_when_asked(tmp_path: Path):
    host = start_host(hosted_code(tmp_path))

    host.send(Read(dataset="orders", slice_values={}, position=None, block_size=5_000))
    answers = [host.receive(), host.receive()]
    host.stop()

    assert answers == [Block(records=[{"id": 1}], cursor={"offset": 1}, position={"offset": 1}), Done(records=1)]
    assert host.exit_code() == 0
