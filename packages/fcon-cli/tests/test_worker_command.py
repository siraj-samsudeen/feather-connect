"""`fcon worker --package <dir>` and `fcon workers [--json]` (running-work; engine-workers, design decisions 3 and 6).

A worker checks each package folder's code against the catalog before it starts, refusing through
the error helper (exit 2); it runs until a stop signal, then exits 0. `fcon workers` lists the
workers and the versions no live worker hosts. They act in the tenant `default`.
"""

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from fcon_server.store.clock import SystemClock
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.migrate import upgrade
from fcon_server.store.pool import OneConnectionEach
from fcon_server.store.transaction import Store
from fcon_server.worker.heartbeats import Hosted, start_worker

pytestmark = pytest.mark.database

type Fcon = Callable[..., tuple[int, str]]  # the `fcon` fixture (conftest.py)

DEFAULT = Context("default", "system:test", "test-1")


@pytest.fixture
def database(empty_database_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[str]:
    """An upgraded database of the test's own, named by FCON_DATABASE_URL; no .env."""
    upgrade(empty_database_url, SystemClock())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FCON_DATABASE_URL", empty_database_url)
    yield empty_database_url


def store_on(database_url: str) -> Store:
    return Store(OneConnectionEach(database_url, "fcon-test"), SystemClock(), new_id)


def test_the_list_of_workers_as_json_shows_each_worker_and_what_it_hosts(database: str, fcon: Fcon):
    worker_id = start_worker(store_on(database), DEFAULT, "0.0.0", (Hosted("orders", "1.0"),))

    code, output = fcon("workers", "--json")

    listing = json.loads(output)
    [worker] = listing["workers"]
    assert code == 0
    assert (worker["id"], worker["code_version"], worker["hosts"], worker["gone"]) == (
        str(worker_id),
        "0.0.0",
        [{"package": "orders", "version": "1.0"}],
        False,
    )


def test_the_list_of_workers_is_a_table_for_people(database: str, fcon: Fcon):
    worker_id = start_worker(store_on(database), DEFAULT, "0.0.0", (Hosted("orders", "1.0"),))

    code, output = fcon("workers")

    [heading, row] = output.splitlines()
    assert code == 0
    assert heading.split() == ["WORKER", "CODE", "HOSTS", "LAST", "HEARD", "FROM", "STATE"]
    assert row.split()[:4] == [str(worker_id), "0.0.0", "orders", "1.0"]
    assert row.split()[-1] == "running"


def test_the_list_says_when_there_are_no_workers(database: str, fcon: Fcon):
    assert fcon("workers") == (0, "no worker is running.\n")
