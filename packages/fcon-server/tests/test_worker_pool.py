"""A worker's hosts: a pool of single-task hosts per package version (engine-workers, design decision 3).

A task takes a host of its version, warm when one is idle; when the task ends the host goes back
to the pool, unless it crashed or was killed. A worker has at most its tasks at once hosts; idle
hosts stop with the worker, and a host never serves two tenants. These tests start real hosts of one small package.
"""

import secrets
from pathlib import Path

import pytest

from fcon_server.worker import pool as pool_module
from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.hosts import HostedCode
from fcon_server.worker.pool import HostPool

DATASETS = """
import fcon_sdk as fc
from fcon_sdk.testing import MemorySource

orders = fc.Dataset("orders", source=MemorySource([{"id": 1}], key="id"), key="id", change=fc.Full())
"""

ORDERS_1, ORDERS_2 = Hosted("orders", "1.0"), Hosted("orders", "2.0")
TENANT_A, TENANT_B = "tenant-a", "tenant-b"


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
    first = pool.take(TENANT_A, ORDERS_1)

    pool.give_back(TENANT_A, ORDERS_1, first)
    second = pool.take(TENANT_A, ORDERS_1)
    pool.give_back(TENANT_A, ORDERS_1, second)
    pool.stop_all()

    assert second is first


def test_a_host_never_serves_a_second_tenant(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    theirs = pool.take(TENANT_A, ORDERS_1)
    pool.give_back(TENANT_A, ORDERS_1, theirs)

    other = pool.take(TENANT_B, ORDERS_1)
    pool.give_back(TENANT_B, ORDERS_1, other)
    pool.stop_all()

    assert other is not theirs


def test_a_stopped_host_is_never_taken_again(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    stopped = pool.take(TENANT_A, ORDERS_1)
    stopped.stop("time_limit")

    pool.give_back(TENANT_A, ORDERS_1, stopped)
    taken = pool.take(TENANT_A, ORDERS_1)
    pool.give_back(TENANT_A, ORDERS_1, taken)
    pool.stop_all()

    assert taken is not stopped


def test_a_full_pool_stops_an_idle_host_of_another_version_to_start_one(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=1)
    first = pool.take(TENANT_A, ORDERS_1)
    pool.give_back(TENANT_A, ORDERS_1, first)

    other = pool.take(TENANT_A, ORDERS_2)
    stopped = first.is_spent
    pool.give_back(TENANT_A, ORDERS_2, other)
    pool.stop_all()

    assert stopped


def test_idle_hosts_stop_with_the_worker(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    host = pool.take(TENANT_A, ORDERS_1)
    pool.give_back(TENANT_A, ORDERS_1, host)

    pool.stop_all()

    assert host.is_spent


def test_an_idle_host_that_died_between_tasks_is_not_taken(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    died = pool.take(TENANT_A, ORDERS_1)
    pool.give_back(TENANT_A, ORDERS_1, died)
    died.process.stop("worker_stopping")  # as an out-of-memory kill would, from outside

    taken = pool.take(TENANT_A, ORDERS_1)
    pool.give_back(TENANT_A, ORDERS_1, taken)
    pool.stop_all()

    assert taken is not died


def test_a_host_that_fails_to_start_gives_its_slot_back(
    code_of: dict[Hosted, HostedCode], monkeypatch: pytest.MonkeyPatch
):
    pool = HostPool(code_of, size=1)

    def refuse(_code: HostedCode) -> None:
        raise OSError("too many open files")

    monkeypatch.setattr(pool_module, "start_host", refuse)
    with pytest.raises(OSError):
        pool.take(TENANT_A, ORDERS_1)
    monkeypatch.undo()
    host = pool.take(TENANT_A, ORDERS_2)
    pool.give_back(TENANT_A, ORDERS_2, host)
    pool.stop_all()

    assert host.is_spent
