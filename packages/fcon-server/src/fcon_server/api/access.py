"""Who calls the API, and what they send (server-commands, design decision 2; ADR 0032).

`api_caller` is the one dependency the API's router puts on every route: it reads
`Authorization: Bearer <token>` and gives the token's caller. A missing, unknown, revoked or
expired token gets the same 401, logged with the request id, never the token; it is not audited,
as no caller is known. `json_body` reads a change's JSON body, refusing one over `LARGEST_BODY`.
No cookie is read, so no form token is needed.
"""

import json
import logging
from typing import cast

from starlette.requests import Request

from fcon_server.api.errors import ApiError, bad_request
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Caller
from fcon_server.users.tokens import token_caller

logger = logging.getLogger("fcon.api")

LARGEST_BODY = 1_000_000  # bytes (design decision 11)
_SCHEME = "bearer "


def _bearer(header: str) -> str | None:
    """The token an `Authorization: Bearer <token>` header gives; None for any other header."""
    if not header.lower().startswith(_SCHEME):
        return None
    return header[len(_SCHEME) :].strip()


def api_caller(request: Request) -> Caller:
    """The caller the request's token acts as, in the request's context the gate made.

    Raises `ApiError` (401) for a missing, unknown, revoked or expired token alike.
    """
    context = cast(Context, request.state.context)
    store = cast(Store, request.app.state.store)
    token = _bearer(request.headers.get("authorization", ""))
    caller = None if token is None else token_caller(store, context, token)
    if caller is None:
        logger.warning(
            "refused an API request %s: its token is missing, unknown, revoked or expired", context.request_id
        )
        raise ApiError(
            401,
            "token-not-valid",
            "the token is not valid here: it is unknown, revoked or expired",
            "Ask an administrator for a new token.",
        )
    return caller


async def json_body(request: Request) -> dict[str, object]:
    """The request's body, one JSON object; an empty body is an empty object.

    Raises `ApiError`: 413 once the body passes `LARGEST_BODY` bytes, read no further; 422 when it
    is not a JSON object, or is nested too deep to read.
    """
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > LARGEST_BODY:
            raise ApiError(413, "body-too-large", "the request's body is over 1 MB", "Send at most 1 MB.")
    try:
        data: object = json.loads(body or b"{}")
    except ValueError, RecursionError:  # RecursionError: nested deeper than the parser's stack
        raise bad_request("the request's body is not JSON", "Send one JSON object.") from None
    if not isinstance(data, dict):
        raise bad_request("the request's body is not a JSON object", "Send one JSON object.")
    return cast(dict[str, object], data)
