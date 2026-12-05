"""Tests of `fcon tokens add|list|revoke` (server-commands, design decision 1).

Run like `fcon users`, on the database the settings name, as `system:fcon-tokens` in the tenant
`default`; the token is printed once, by `add`, and never by `list`. Every refusal goes through
the error helper, exit code 2.
"""

import re
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from fcon_cli.main import main
from fcon_server.store.clock import SystemClock
from fcon_server.store.migrate import upgrade

pytestmark = pytest.mark.database

TOKEN = re.compile(r"fcon_[A-Za-z0-9_-]{43}")


@pytest.fixture
def database(empty_database_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[str]:
    """An upgraded database of the test's own, named by FCON_DATABASE_URL; no .env."""
    upgrade(empty_database_url, SystemClock())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FCON_DATABASE_URL", empty_database_url)
    yield empty_database_url


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(["tokens", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_add_prints_the_token_once(database: str, capsys: pytest.CaptureFixture[str]):
    code, out, _ = run(capsys, "add", "ci", "--role", "developer")

    assert (code, len(TOKEN.findall(out))) == (0, 1)


def test_add_says_what_was_made(database: str, capsys: pytest.CaptureFixture[str]):
    _, out, _ = run(capsys, "add", "ci", "--role", "operator", "--expires-in-days", "7")

    assert out.splitlines()[0].startswith("made the token ci, an operator's, until ")


def test_the_token_is_made_by_the_tokens_command(database: str, capsys: pytest.CaptureFixture[str]):
    run(capsys, "add", "ci", "--role", "developer", "--personal-data")

    with psycopg.connect(database) as connection:
        made = connection.execute(
            "SELECT tenant_id, created_by, is_personal_data_allowed FROM fcon.api_token"
        ).fetchall()
    assert made == [("default", "system:fcon-tokens", True)]


def test_add_needs_a_role(database: str, capsys: pytest.CaptureFixture[str]):
    code, _, err = run(capsys, "add", "ci")

    assert (code, "--role" in err) == (2, True)


def test_an_administrators_token_is_not_offered(database: str, capsys: pytest.CaptureFixture[str]):
    code, _, err = run(capsys, "add", "ci", "--role", "administrator")

    assert (code, "invalid choice" in err) == (2, True)


def test_a_name_taken_is_refused(database: str, capsys: pytest.CaptureFixture[str]):
    run(capsys, "add", "ci", "--role", "viewer")

    code, _, err = run(capsys, "add", "ci", "--role", "viewer")

    assert (code, err.splitlines()) == (
        2,
        ["error: a token is named ci already.", "  Choose another name, or revoke it: fcon tokens revoke ci"],
    )


def test_a_name_not_allowed_is_refused(database: str, capsys: pytest.CaptureFixture[str]):
    code, _, err = run(capsys, "add", "CI", "--role", "viewer")

    assert (code, err.splitlines()[0]) == (2, "error: 'CI' cannot name a token.")


def test_an_expiry_beyond_a_year_is_refused(database: str, capsys: pytest.CaptureFixture[str]):
    code, _, err = run(capsys, "add", "ci", "--role", "viewer", "--expires-in-days", "400")

    assert (code, err.splitlines()[0]) == (2, "error: a token lasts from 1 to 365 days, not 400.")


def test_the_list_never_shows_a_token(database: str, capsys: pytest.CaptureFixture[str]):
    run(capsys, "add", "ci", "--role", "developer", "--personal-data")
    run(capsys, "add", "dash", "--role", "viewer")
    run(capsys, "revoke", "dash")

    code, out, _ = run(capsys, "list")

    lines = [re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d UTC", "<time>", line) for line in out.splitlines()]
    assert (code, lines) == (
        0,
        [
            "NAME  ROLE       PERSONAL DATA  STATE    EXPIRES",
            "ci    developer  yes            active   <time>",
            "dash  viewer     no             revoked  <time>",
        ],
    )


def test_an_empty_list_says_so(database: str, capsys: pytest.CaptureFixture[str]):
    _, out, _ = run(capsys, "list")

    assert out == "no tokens yet.\n"


def test_revoke_says_so(database: str, capsys: pytest.CaptureFixture[str]):
    run(capsys, "add", "ci", "--role", "viewer")

    code, out, _ = run(capsys, "revoke", "ci")

    assert (code, out) == (0, "revoked the token ci: it no longer works.\n")


def test_revoking_twice_says_it_was_already(database: str, capsys: pytest.CaptureFixture[str]):
    run(capsys, "add", "ci", "--role", "viewer")
    run(capsys, "revoke", "ci")

    _, out, _ = run(capsys, "revoke", "ci")

    assert out == "the token ci is revoked already.\n"


def test_revoking_an_unknown_token_is_refused(database: str, capsys: pytest.CaptureFixture[str]):
    code, _, err = run(capsys, "revoke", "ci")

    assert (code, err.splitlines()) == (2, ["error: no token is named ci.", "  See the tokens: fcon tokens list"])
