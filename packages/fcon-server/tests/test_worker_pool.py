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
from fcon_server.worker.pool import FIRST_PAUSE_S, HostPool
from fcon_server.worker.protocol import Read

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


def test_a_killed_host_is_never_taken_again(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    killed = pool.take(ORDERS_1)
    killed.kill()

    pool.give_back(ORDERS_1, killed)
    taken = pool.take(ORDERS_1)
    pool.give_back(ORDERS_1, taken)
    pool.stop_all()

    assert taken is not killed


def test_a_full_pool_stops_an_idle_host_of_another_version_to_start_one(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=1)
    first = pool.take(ORDERS_1)
    pool.give_back(ORDERS_1, first)

    other = pool.take(ORDERS_2)
    stopped = first.exit_code() is not None
    pool.give_back(ORDERS_2, other)
    pool.stop_all()

    assert stopped


def test_idle_hosts_stop_with_the_worker(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    host = pool.take(ORDERS_1)
    pool.give_back(ORDERS_1, host)

    pool.stop_all()

    assert host.exit_code() == 0


BROKEN = Hosted("orders", "3.0")


class Clock:
    """A steady clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def failed_start(pool: HostPool, hosted: Hosted) -> None:
    """A task's try of the version's host, which ends before it answers."""
    host = pool.take(hosted)
    host.send(Read(dataset="orders", slice_values={}, position=None, block_size=5_000))
    with pytest.raises(EOFError):
        host.receive()
    assert host.has_not_started()
    pool.give_back(hosted, host)


def test_a_version_whose_host_fails_to_start_is_failing_and_waits_a_growing_pause(
    code_of: dict[Hosted, HostedCode], tmp_path: Path
):
    clock = Clock()
    pool = HostPool({**code_of, BROKEN: HostedCode(BROKEN, tmp_path, "not_a_module")}, size=2, clock=clock)

    failed_start(pool, BROKEN)
    after_one = (pool.states()[BROKEN], BROKEN in pool.ready())
    clock.now += FIRST_PAUSE_S
    ready_after_first_pause = BROKEN in pool.ready()
    failed_start(pool, BROKEN)
    clock.now += FIRST_PAUSE_S
    ready_too_soon = BROKEN in pool.ready()
    clock.now += FIRST_PAUSE_S
    ready_after_second_pause = BROKEN in pool.ready()
    pool.stop_all()

    assert after_one == ("failing", False)
    assert (ready_after_first_pause, ready_too_soon, ready_after_second_pause) == (True, False, True)
    assert pool.states()[ORDERS_1] == "running"


def test_a_version_is_starting_until_its_host_answers_then_running(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    host = pool.take(ORDERS_1)
    starting = pool.states()[ORDERS_1]

    host.send(Read(dataset="orders", slice_values={}, position=None, block_size=5_000))
    host.receive()
    answering = pool.states()[ORDERS_1]
    host.receive()
    pool.give_back(ORDERS_1, host)
    pool.stop_all()

    assert (starting, answering) == ("starting", "running")


def test_a_host_given_back_mid_read_is_killed_and_the_next_task_gets_a_fresh_one(code_of: dict[Hosted, HostedCode]):
    pool = HostPool(code_of, size=2)
    mid_read = pool.take(ORDERS_1)
    mid_read.send(Read(dataset="orders", slice_values={}, position=None, block_size=5_000))
    mid_read.receive()  # its first block; its `done` is still to come when its task ends in an error

    pool.give_back(ORDERS_1, mid_read)
    taken = pool.take(ORDERS_1)
    pool.give_back(ORDERS_1, taken)
    pool.stop_all()

    assert taken is not mid_read
    assert mid_read.exit_code() is not None
