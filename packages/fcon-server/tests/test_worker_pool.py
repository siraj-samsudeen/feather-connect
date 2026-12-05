"""A worker's hosts: a pool of single-task hosts per package version (engine-workers, design decision 3).

A task takes a host of its version, warm when one is idle; when the task ends the host goes back
to the pool, unless it crashed or was killed. A worker has at most its tasks at once hosts; idle
hosts stop with the worker. These tests start real hosts of one small package.
"""

import secrets
from pathlib import Path

import pytest

from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.hosts import HostedCode
from fcon_server.worker.pool import HostPool

DATASETS = """
import fcon_sdk as fc
from fcon_sdk.testing import MemorySource

orders = fc.Dataset("orders", source=MemorySource([{"id": 1}], key="id"), key="id", change=fc.Full())
"""

ORDERS_1, ORDERS_2 = Hosted("orders", "1.0"), Hosted("orders", "2.0")


@pytest.fixture
def code_of(tmp_path: Path) -> dict[Hosted, HostedCode]:
    """The code of orders 1.0 and 2.0: one small package, written once, hosted as either version."""
    module = f"orders_{secrets.token_hex(3)}"
    (tmp_path / module).mkdir()
    (tmp_path / module / "__init__.py").write_text('"""A test package."""\n', encoding="utf-8")
    (tmp_path / module / "datasets.py").write_text(DATASETS, encoding="utf-8")
    return {each: HostedCode(each, tmp_path, module) for each in (ORDERS_1, ORDERS_2)}


def test_a_host_given_back_is_taken_by_the_next_task_of_its_version(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    first = pool.take(ORDERS_1)

    pool.give_back(ORDERS_1, first)
    second = pool.take(ORDERS_1)
    pool.give_back(ORDERS_1, second)
    pool.stop_all()

    assert second is first
