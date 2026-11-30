"""Fixtures of the command line's tests.

`fcon`: runs the command line in this process and gives its exit code and what it printed.
`project`: a new project `shop-flows` with the flow `orders-sync`, made by `fcon new` in the
test's own folder, which becomes the current folder.
"""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def restore_root_logger() -> Iterator[None]:
    """configure_logging() replaces the root logger's handler: each test gets it back."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


type Fcon = Callable[..., tuple[int, str]]


@pytest.fixture
def fcon(capsys: pytest.CaptureFixture[str]) -> Fcon:
    """Runs `fcon <arguments>` in this process: its exit code, and its stdout and stderr together."""
    from fcon_cli.main import main

    def run(*arguments: str) -> tuple[int, str]:
        code = main(list(arguments))
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    return run


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fcon: Fcon) -> Path:
    """The folder of a new project `shop-flows` with the flow `orders-sync`, the current folder."""
    folder = tmp_path / "shop-flows"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.delenv("FCON_SECRET_CRM_TOKEN", raising=False)
    code, output = fcon("new", "flow", "orders-sync")
    assert code == 0, output
    return folder
