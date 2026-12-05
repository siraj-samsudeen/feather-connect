"""The API's door (server-commands, design decision 2; ADR 0032): one token check on every route.

The gate opens `/api/` exactly as Starlette routes it; the router checks `Authorization: Bearer`
on each route, and gives the same 401 for a missing, unknown, revoked or expired token, logged
with the request id, never the token. Errors are `{"error": {"code", "message", "fix"}}`; a body
over 1 MB is refused; a change from another site is still refused by the gate.
"""

import asyncio
import logging
import secrets
from collections.abc import Callable
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.types import Message

from fcon_server.api.access import api_caller
from fcon_server.api.environment import Environment
from fcon_server.api.routes import PREFIX, router
from fcon_server.app import build_app, create_app
from fcon_server.signing import SecretKeys
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Caller, Role
from fcon_server.users.tenant import request_tenant
from fcon_server.users.tokens import revoke_token

pytestmark = pytest.mark.database

KEYS = SecretKeys("a-test-secret-key-of-32-characters-or-more")
ADMINISTRATOR = Caller(Context(request_tenant(), "system:fcon-tokens", "test-tokens"), Role.ADMINISTRATOR)
type MakeToken = Callable[..., str]

NOT_VALID = {
    "error": {
        "code": "token-not-valid",
        "message": "the token is not valid here: it is unknown, revoked or expired",
        "fix": "Ask an administrator for a new token.",
    }
}


def api_routes() -> list[tuple[str, str]]:
    """Every route of the API, as (method, path with each parameter filled in)."""
    found: list[tuple[str, str]] = []
    for route in router(Environment("staging")).routes:
        if isinstance(route, APIRoute):
            path = route.path.replace("{task_id}", str(uuid4()))
            found += [(method, path) for method in sorted(route.methods or ())]
    return found


def test_the_api_has_routes_under_its_prefix():
    assert api_routes() and all(path.startswith(PREFIX) for _, path in api_routes())


def test_every_api_route_refuses_a_request_without_a_token(api: TestClient):
    answers = {(method, path): api.request(method, path, json={}) for method, path in api_routes()}

    assert {key: (each.status_code, each.json()) for key, each in answers.items()} == {
        key: (401, NOT_VALID) for key in answers
    }


@pytest.mark.parametrize("header", ["Bearer fcon_unknown", "Basic Y2k6eA==", "Bearer", "fcon_x"])
def test_a_token_not_known_gets_the_same_refusal(api: TestClient, header: str):
    answer = api.get("/api/v1/status", headers={"Authorization": header})

    assert (answer.status_code, answer.json()) == (401, NOT_VALID)


def test_a_revoked_token_gets_the_same_refusal(api: TestClient, make_token: MakeToken, store: Store):
    name = f"gone-{secrets.token_hex(3)}"
    token = make_token(Role.VIEWER, name=name)
    revoke_token(store, ADMINISTRATOR, name)

    answer = api.get("/api/v1/status", headers={"Authorization": f"Bearer {token}"})

    assert (answer.status_code, answer.json()) == (401, NOT_VALID)


def test_a_refused_token_is_logged_with_the_request_id_never_the_token(
    api: TestClient, caplog: pytest.LogCaptureFixture
):
    with caplog.at_level(logging.WARNING, logger="fcon.api"):
        api.get("/api/v1/status", headers={"Authorization": "Bearer fcon_a-guess"})

    [line] = [record.getMessage() for record in caplog.records if record.name == "fcon.api"]
    assert ("request " in line, "fcon_a-guess" in line) == (True, False)


def test_a_live_token_reaches_the_route(api: TestClient, make_token: MakeToken):
    answer = api.get("/api/v1/status", headers={"Authorization": f"Bearer {make_token(Role.VIEWER)}"})

    assert (answer.status_code, answer.json()["environment"]) == (200, "staging")


def raw_status(database_url: str, path: str) -> int:
    """The status the whole app answers a GET of `path` with, sent as it is: no client tidies it first."""
    app = create_app(database_url, keys=KEYS, pool_size=1)
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
        "scheme": "http",
        "root_path": "",
    }
    asyncio.run(app(scope, receive, send))
    return sent[0]["status"]


@pytest.mark.parametrize("path", ["/API/v1/status", "//api/v1/status"])
def test_only_the_exact_prefix_is_open(database_url: str, path: str):
    """Not open: a visitor is sent to sign in."""
    assert raw_status(database_url, path) == 303


def test_a_path_climbing_out_of_the_api_reaches_no_page(database_url: str):
    """Starlette routes the path as it came, so `/api/../` is under /api/ and is no route at all."""
    assert raw_status(database_url, "/api/../") == 404


def test_a_change_from_another_site_is_still_refused(api: TestClient, make_token: MakeToken):
    answer = api.post(
        f"/api/v1/tasks/{uuid4()}/retry",
        json={"row_version": 1},
        headers={"Authorization": f"Bearer {make_token(Role.OPERATOR)}", "Origin": "https://elsewhere.example"},
    )

    assert answer.status_code == 403


def test_a_body_over_1_mb_is_refused(api: TestClient, make_token: MakeToken):
    answer = api.post(
        f"/api/v1/tasks/{uuid4()}/retry",
        content=b'{"reason": "' + b"x" * 1_000_000 + b'"}',
        headers={"Authorization": f"Bearer {make_token(Role.OPERATOR)}", "Content-Type": "application/json"},
    )

    assert (answer.status_code, answer.json()["error"]["code"]) == (413, "body-too-large")


@pytest.mark.parametrize("body", [b"not json", b"[1]"], ids=["not-json", "not-an-object"])
def test_a_body_that_is_not_a_json_object_is_refused(api: TestClient, make_token: MakeToken, body: bytes):
    answer = api.post(
        f"/api/v1/tasks/{uuid4()}/retry",
        content=body,
        headers={"Authorization": f"Bearer {make_token(Role.OPERATOR)}", "Content-Type": "application/json"},
    )

    assert (answer.status_code, answer.json()["error"]["code"]) == (422, "bad-request")


def test_a_parameter_of_the_wrong_form_is_refused_in_the_apis_form(api: TestClient, make_token: MakeToken):
    answer = api.get("/api/v1/tasks/not-an-id", headers={"Authorization": f"Bearer {make_token(Role.VIEWER)}"})

    assert (answer.status_code, answer.json()["error"]["code"]) == (422, "bad-request")


def test_the_api_answers_503_when_the_database_does_not(make_token: MakeToken):
    token = make_token(Role.VIEWER)
    app = create_app("postgresql://nobody:secret@127.0.0.1:9/nowhere", keys=KEYS, pool_size=1)
    client = TestClient(app)  # its pool never opens: the database is out of reach at once

    answer = client.get("/api/v1/status", headers={"Authorization": f"Bearer {token}"})

    assert (answer.status_code, answer.json()["error"]["code"]) == (503, "database-unavailable")


def test_a_bug_behind_an_api_route_stays_a_bug():
    """Only the refusals the services define take the API's form; anything else reaches the error page."""

    def broken() -> None:
        raise RuntimeError("a bug")

    app = build_app("postgresql://nobody:secret@127.0.0.1:9/nowhere", keys=KEYS, pool_size=1)
    app.dependency_overrides[api_caller] = broken
    client = TestClient(app, raise_server_exceptions=False)

    answer = client.get("/api/v1/status")

    assert (answer.status_code, answer.headers["content-type"].startswith("text/html")) == (500, True)


def test_a_body_nested_too_deep_to_read_is_refused(api: TestClient, make_token: MakeToken):
    answer = api.post(
        f"/api/v1/tasks/{uuid4()}/retry",
        content=b"[" * 200_000 + b"]" * 200_000,
        headers={"Authorization": f"Bearer {make_token(Role.OPERATOR)}", "Content-Type": "application/json"},
    )

    assert (answer.status_code, answer.json()["error"]["code"]) == (422, "bad-request")


@pytest.mark.parametrize("body", [b"not json", b'{"row_version": "one"}'], ids=["not-json", "no-row-version"])
def test_a_viewers_retry_is_refused_whatever_its_body(api: TestClient, make_token: MakeToken, body: bytes):
    answer = api.post(
        f"/api/v1/tasks/{uuid4()}/retry",
        content=body,
        headers={"Authorization": f"Bearer {make_token(Role.VIEWER)}", "Content-Type": "application/json"},
    )

    assert (answer.status_code, answer.json()["error"]["code"]) == (403, "not-allowed")
