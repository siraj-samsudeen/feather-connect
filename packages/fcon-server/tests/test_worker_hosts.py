"""A package host as the worker runs it: a child process of its own, talked to in lines (ADR 0031).

The host is started with a host's environment and the package's `src` folder on its path, in a
process group of its own so a stop signal sent to the worker's group lets the current read finish.
"""

import logging
import secrets
import threading
import time
from pathlib import Path

import pytest

from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.hosts import HostedCode, kill_group_command, start_host
from fcon_server.worker.protocol import Block, Done, ProtocolError, Read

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


def test_a_killed_host_has_no_more_answers(tmp_path: Path):
    host = start_host(hosted_code(tmp_path))

    host.kill()

    with pytest.raises(EOFError):
        host.receive()
    host.close()


def test_what_a_host_writes_to_its_standard_error_goes_to_the_workers_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    host = start_host(hosted_code(tmp_path, "import sys\nprint('the shop says hello', file=sys.stderr)\n" + DATASETS))
    caplog.set_level(logging.INFO, logger="fcon.worker")

    host.stop()
    for _ in range(50):  # the log's thread reads what the host wrote until it ends
        if "the shop says hello" in caplog.text:
            break
        time.sleep(0.1)

    assert "host orders 1.0: the shop says hello" in caplog.text


def test_what_package_code_prints_does_not_break_the_hosts_answers(tmp_path: Path):
    host = start_host(hosted_code(tmp_path, "print('the shop says hello', flush=True)\n" + DATASETS))

    host.send(Read(dataset="orders", slice_values={}, position=None, block_size=5_000))
    answers = [host.receive(), host.receive()]
    host.stop()

    assert answers == [Block(records=[{"id": 1}], cursor={"offset": 1}, position={"offset": 1}), Done(records=1)]


def test_a_host_that_writes_a_line_that_is_no_message_is_never_given_another_task(tmp_path: Path):
    host = start_host(hosted_code(tmp_path, "import os\nos.write(1, b'not a message' + bytes([10]))\n" + DATASETS))

    with pytest.raises(ProtocolError):
        host.receive()
    host.kill()
    host.close()

    assert host.is_spent


def test_a_host_whose_package_fails_to_load_ends_as_not_started(tmp_path: Path):
    host = start_host(hosted_code(tmp_path, "import a_library_not_installed\n" + DATASETS))

    host.send(Read(dataset="orders", slice_values={}, position=None, block_size=5_000))
    with pytest.raises(EOFError):
        host.receive()
    host.close()

    assert host.has_not_started()


SPAWNING = """
import subprocess
import sys
import time

import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource


class Spawning(MemorySource):
    # A source that starts a child process holding the host's answers open, then hangs.

    def read(self, ctx, pos, partition=None):
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], stdout=1)
        while True:
            time.sleep(1)
        yield from ()


orders = fc.Dataset("orders", source=Spawning([], key="id"), key="id", change=fc.Full())
flow = fc.Flow("orders-copy", orders, to=[MemoryDestination("orders-copy-destination")])
"""


def test_a_killed_host_whose_package_started_a_child_has_no_more_answers(tmp_path: Path):
    host = start_host(hosted_code(tmp_path, SPAWNING))
    host.send(Read(dataset="orders", slice_values={}, position=None, block_size=5_000))
    time.sleep(2)  # the child has started
    ended: list[BaseException] = []

    host.kill()
    receiving = threading.Thread(target=lambda: ended.append(pytest.raises(EOFError, host.receive).value))
    receiving.start()
    receiving.join(5)

    assert not receiving.is_alive()
    assert len(ended) == 1
    host.close()


@pytest.mark.parametrize(
    ("is_windows", "command"),
    [(True, ["taskkill", "/F", "/T", "/PID", "4321"]), (False, ["kill", "-KILL", "-4321"])],
)
def test_a_hosts_group_is_killed_by_the_systems_own_command(is_windows: bool, command: list[str]):
    assert kill_group_command(4321, is_windows=is_windows) == command
