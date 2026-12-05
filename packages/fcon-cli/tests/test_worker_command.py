"""`fcon worker --package <dir>` and `fcon workers [--json]` (running-work; engine-workers, design decisions 3 and 6).

A worker checks each package folder's code against the catalog before it starts, refusing through
the error helper (exit 2); it runs until a stop signal, then exits 0. `fcon workers` lists the
workers and the versions no live worker hosts. They act in the tenant `default`.
"""

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import UUID

import pytest
from psycopg.types.json import Jsonb

from fcon_server.engine.runs import NewRun, add_run
from fcon_server.engine.tasks import NewTask, add_task
from fcon_server.store.clock import SystemClock
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.migrate import upgrade
from fcon_server.store.pool import OneConnectionEach
from fcon_server.store.tables import CATALOG_ENTRY, PACKAGE_VERSION, PARTITION
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Caller, Role
from fcon_server.worker.code import code_checksum
from fcon_server.worker.heartbeats import Hosted, beat, start_worker
from fcon_server.worker.listing import list_workers

pytestmark = pytest.mark.database

type Fcon = Callable[..., tuple[int, str]]  # the `fcon` fixture (conftest.py)

DEFAULT = Context("default", "system:test", "test-1")
WITHIN_S = 60  # a worker's start: its code read in a process of its own


@pytest.fixture
def database(empty_database_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[str]:
    """An upgraded database of the test's own, named by FCON_DATABASE_URL; no .env."""
    upgrade(empty_database_url, SystemClock())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FCON_DATABASE_URL", empty_database_url)
    yield empty_database_url


PYPROJECT = """[project]
name = "orders"
version = "1.0"
"""

DATASETS = """
import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource

orders = fc.Dataset("orders", source=MemorySource([{"id": 1}], key="id"), key="id", change=fc.Full())
flow = fc.Flow("orders-copy", orders, to=[MemoryDestination("orders-copy-destination")])
"""


def store_on(database_url: str) -> Store:
    return Store(OneConnectionEach(database_url, "fcon-test"), SystemClock(), new_id)


def package_folder(parent: Path) -> Path:
    """The package orders 1.0, laid out as `fcon new` lays out a project, with one dataset and its flow."""
    folder = parent / "orders-1.0"
    (folder / "src" / "orders").mkdir(parents=True)
    (folder / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (folder / "fcon.toml").write_text("contract = 1\n", encoding="utf-8")
    (folder / "src" / "orders" / "__init__.py").write_text('"""orders."""\n', encoding="utf-8")
    (folder / "src" / "orders" / "datasets.py").write_text(DATASETS, encoding="utf-8")
    return folder


def recorded(database_url: str, checksum: str) -> None:
    """The package orders 1.0, recorded in the default tenant's catalog with that checksum."""
    with store_on(database_url).transaction(DEFAULT) as tx:
        tx.insert(PACKAGE_VERSION, {"package": "orders", "version": "1.0", "checksum": checksum})


def test_the_list_of_workers_as_json_shows_each_worker_and_what_it_hosts(database: str, fcon: Fcon):
    worker_id = start_worker(store_on(database), DEFAULT, "0.0.0", (Hosted("orders", "1.0"),))

    code, output = fcon("workers", "--json")

    listing = json.loads(output)
    [worker] = listing["workers"]
    assert code == 0
    assert (worker["id"], worker["code_version"], worker["hosts"], worker["gone"]) == (
        str(worker_id),
        "0.0.0",
        [{"package": "orders", "version": "1.0", "state": "running"}],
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


def test_the_table_names_a_host_that_is_not_running_with_its_state(database: str, fcon: Fcon):
    worker_id = start_worker(store_on(database), DEFAULT, "0.0.0", (Hosted("orders", "1.0"), Hosted("orders", "2.0")))
    beat(
        store_on(database), DEFAULT, worker_id, {Hosted("orders", "1.0"): "running", Hosted("orders", "2.0"): "failing"}
    )

    code, output = fcon("workers")

    assert code == 0
    assert "orders 1.0, orders 2.0 (failing)" in output


def queue_read(database_url: str, version: str) -> None:
    """A run of a flow of the package orders at `version`, with a read task queued on that version."""
    with store_on(database_url).transaction(DEFAULT) as tx:
        recorded_version = tx.insert(PACKAGE_VERSION, {"package": "orders", "version": version, "checksum": "0" * 64})
        entry = {"kind": "flow", "name": "orders.orders-copy", "package": "orders", "is_in_code": True}
        flow = tx.insert(CATALOG_ENTRY, {**entry, "package_version_id": recorded_version["id"]})
        flow_id = UUID(str(flow["id"]))
        partition = tx.insert(PARTITION, {"dataset_id": new_id(), "values": Jsonb({}), "values_key": "{}"})
        run_id = add_run(tx, NewRun(flow_id=flow_id, started_by="backfill"))
        add_task(tx, NewTask("read", flow_id, version, run_id=run_id, partition_id=UUID(str(partition["id"]))))


def test_the_list_names_the_versions_waiting_work_needs_and_no_worker_hosts(database: str, fcon: Fcon):
    queue_read(database, "1.0")

    code, output = fcon("workers")

    assert (code, output) == (0, "no worker is running.\nno worker hosts orders 1.0, which waiting work needs.\n")


def test_the_list_says_when_there_are_no_workers(database: str, fcon: Fcon):
    assert fcon("workers") == (0, "no worker is running.\n")


def test_a_worker_for_code_other_than_the_recorded_versions_does_not_start(database: str, fcon: Fcon, tmp_path: Path):
    recorded(database, "0" * 64)

    code, output = fcon("worker", "--package", str(package_folder(tmp_path)))

    assert code == 2
    assert output.startswith("error: the code of orders differs from version 1.0 in the catalog.")
    assert "Record it first" in output
    assert fcon("workers") == (0, "no worker is running.\n")


def stop_signal(process: subprocess.Popen[bytes]) -> None:
    """Asks the process to stop as a container or a person at a terminal does."""
    if sys.platform == "win32":
        process.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        process.send_signal(signal.SIGTERM)


def test_a_worker_runs_listed_until_a_stop_signal_then_ends_well(database: str, tmp_path: Path):
    folder = package_folder(tmp_path)
    recorded(database, code_checksum(folder / "src", "orders", package="orders", version="1.0"))
    store, viewer = store_on(database), Caller(DEFAULT, Role.VIEWER)
    process = subprocess.Popen(
        [sys.executable, "-m", "fcon_cli", "worker", "--package", str(folder)],
        cwd=tmp_path,
        env={**os.environ, "FCON_DATABASE_URL": database, "FCON_LOG_FORMAT": "text"},
        stdin=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        # Its own process group, so the stop signal reaches it alone.
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        start_new_session=sys.platform != "win32",
    )
    deadline = time.monotonic() + WITHIN_S
    while not list_workers(store, viewer).workers and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.2)
    assert [each.hosts for each in list_workers(store, viewer).workers] == [(Hosted("orders", "1.0"),)]

    stop_signal(process)

    _, log = process.communicate(timeout=WITHIN_S)
    assert process.returncode == 0
    assert list_workers(store, viewer).workers == ()
    assert b"INFO worker started: tenant=default worker=" in log
    assert b"INFO worker stopped: tenant=default worker=" in log


def test_a_worker_for_code_that_cannot_be_imported_does_not_start(database: str, fcon: Fcon, tmp_path: Path):
    folder = package_folder(tmp_path)
    (folder / "src" / "orders" / "datasets.py").write_text("import no_such_library", encoding="utf-8")
    recorded(database, "0" * 64)

    code, output = fcon("worker", "--package", str(folder))

    assert code == 2
    assert output.startswith("error: the code of orders 1.0 cannot be read: ")
    assert "no_such_library" in output


def test_a_worker_with_tasks_at_once_that_are_not_a_number_does_not_start(
    database: str, fcon: Fcon, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("FCON_WORKER_TASKS", "many")

    code, output = fcon("worker", "--package", str(package_folder(tmp_path)))

    assert code == 2
    assert output.startswith("error: FCON_WORKER_TASKS is not a number of tasks: many.")
