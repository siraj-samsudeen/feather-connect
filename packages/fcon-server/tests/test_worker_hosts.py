"""A package host as the worker runs it: #53's host process, and whether it may be given another task.

The protocol itself is tested in `test_hosting.py`; here, only what the pool relies on: a host
stopped or ended is spent, and one between tasks closes cleanly.
"""

import secrets
from pathlib import Path

from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.hosts import HostedCode, start_host

DATASETS = """
import fcon_sdk as fc
from fcon_sdk.testing import MemorySource

orders = fc.Dataset("orders", source=MemorySource([{"id": 1}], key="id"), key="id", change=fc.Full())
"""


def hosted_code(folder: Path) -> HostedCode:
    """The package orders 1.0 written under `folder`, in a module of a name of its own, as the worker hosts it."""
    module = f"orders_{secrets.token_hex(3)}"
    (folder / module).mkdir()
    (folder / module / "__init__.py").write_text('"""A test package."""\n', encoding="utf-8")
    (folder / module / "datasets.py").write_text(DATASETS, encoding="utf-8")
    return HostedCode(Hosted("orders", "1.0"), folder, module)


def test_a_new_host_is_not_spent_and_closes_between_tasks(tmp_path: Path):
    host = start_host(hosted_code(tmp_path))

    assert not host.is_spent
    host.close()

    assert host.is_spent


def test_a_stopped_host_is_spent_and_its_end_is_not_its_tasks_doing(tmp_path: Path):
    host = start_host(hosted_code(tmp_path))

    host.stop("lease_lost")
    host.stop("time_limit")  # a time limit racing the lost lease: the first reason stands
    crash = host.ended()
    host.close()

    assert host.is_spent
    assert host.process.stopped_for == "lease_lost"
    assert not crash.caused_by_task
