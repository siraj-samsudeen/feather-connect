"""API tokens (server-commands, design decision 1; ADR 0032): made, listed and revoked, and found for a request.

An administrator makes a token on the server's machine (`fcon tokens`); a program sends it to the
API as `Authorization: Bearer <token>`. A token is `fcon_` and 43 URL-safe characters (32 random
bytes), shown once; `fcon.api_token` keeps only its SHA-256, a secret column the audit log never
shows. A token has a name unique in its tenant, a role (viewer, operator or developer: never the
administrator's), the right to see personal data or not, and an expiry, 90 days unless told, at
most 365. Making and revoking are store writes, so both are audited. The API's check
(`token_caller`) reads the row fresh on each request, within the request's tenant only.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from uuid import UUID

from fcon_server.store.context import Context
from fcon_server.store.errors import AlreadyExistsError
from fcon_server.store.tables import API_TOKEN
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Action, Caller, Role, require

PREFIX = "fcon_"
RANDOM_BYTES = 32  # 43 URL-safe characters: a 256-bit token can't be guessed (design decision 1)
LONGEST = len(PREFIX) + 43
DAYS = 90  # how long a token lasts unless told (design decision 1)
MOST_DAYS = 365
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
ACTIVE, REVOKED, EXPIRED = "active", "revoked", "expired"


@dataclass(frozen=True)
class NewToken:
    """A token to make: its name, its role, whether it may see personal data, and how many days it lasts."""

    name: str
    role: Role
    may_see_personal_data: bool = False
    expires_in_days: int = DAYS


@dataclass(frozen=True)
class MadeToken:
    """A token just made: its name, role and expiry, and the token itself, which is shown only this once."""

    name: str
    role: Role
    expires_at: datetime
    token: str = field(repr=False)


@dataclass(frozen=True)
class ListedToken:
    """A token as the list shows it, never the token itself: `state` is active, revoked or expired."""

    name: str
    role: Role
    may_see_personal_data: bool
    expires_at: datetime
    state: str


class TokenNameNotAllowedError(Exception):
    """The name is not 1 to 64 of a-z, 0-9, `.`, `_` and `-`, starting with a letter or digit."""

    def __init__(self, name: str) -> None:
        super().__init__(f"{name!r} cannot name a token")
        self.name = name


class TokenNameTakenError(Exception):
    """Another token of the tenant has the name, revoked or not."""

    def __init__(self, name: str) -> None:
        super().__init__(f"a token is named {name} already")
        self.name = name


class RoleNotAllowedError(Exception):
    """A token never carries the administrator's role: administration stays on the server's machine."""

    def __init__(self) -> None:
        super().__init__("a token is a viewer's, an operator's or a developer's, never an administrator's")


class ExpiryOutOfRangeError(Exception):
    """A token lasts from 1 to `MOST_DAYS` days."""

    def __init__(self, days: int) -> None:
        super().__init__(f"a token lasts from 1 to {MOST_DAYS} days, not {days}")
        self.days = days


class NoSuchTokenError(Exception):
    """No token of the tenant has the name."""

    def __init__(self, name: str) -> None:
        super().__init__(f"no token is named {name}")
        self.name = name


def _hash(token: str) -> str:
    """The token's SHA-256, as hex: what the table keeps and the lookup finds."""
    return hashlib.sha256(token.encode()).hexdigest()


def _refuse_new(new: NewToken) -> None:
    """Raises the refusal of a token that cannot be made: its name, its role or its expiry."""
    if not NAME.fullmatch(new.name):
        raise TokenNameNotAllowedError(new.name)
    if new.role is Role.ADMINISTRATOR:
        raise RoleNotAllowedError
    if not 1 <= new.expires_in_days <= MOST_DAYS:
        raise ExpiryOutOfRangeError(new.expires_in_days)


def make_token(store: Store, caller: Caller, new: NewToken) -> MadeToken:
    """Makes a token for an administrator, and gives it, with the token shown only this once.

    Raises `TokenNameNotAllowedError`, `RoleNotAllowedError`, `ExpiryOutOfRangeError`, or
    `TokenNameTakenError` when another token of the tenant has the name.
    """
    require(store, caller, Action.MANAGE_TOKENS)
    _refuse_new(new)
    token = PREFIX + secrets.token_urlsafe(RANDOM_BYTES)
    try:
        with store.transaction(caller.context) as tx:
            expires_at = tx.now() + timedelta(days=new.expires_in_days)
            tx.insert(
                API_TOKEN,
                {
                    "name": new.name,
                    "role": new.role.value,
                    "is_personal_data_allowed": new.may_see_personal_data,
                    "token_hash": _hash(token),
                    "expires_at": expires_at,
                },
            )
    except AlreadyExistsError:
        raise TokenNameTakenError(new.name) from None
    return MadeToken(new.name, new.role, expires_at, token)


@dataclass(frozen=True)
class _Token:
    """A token's row as the queries read it, without its hash."""

    id: UUID
    name: str
    role: str
    is_personal_data_allowed: bool
    expires_at: datetime
    revoked_at: datetime | None
    row_version: int

    def state(self, now: datetime) -> str:
        """Revoked, expired at `now`, or active."""
        if self.revoked_at is not None:
            return REVOKED
        return EXPIRED if self.expires_at <= now else ACTIVE


_COLUMNS = "SELECT id, name, role, is_personal_data_allowed, expires_at, revoked_at, row_version FROM fcon.api_token"
_BY_HASH = _COLUMNS + " WHERE tenant_id = %(tenant_id)s AND token_hash = %(token_hash)s"
_BY_NAME = _COLUMNS + " WHERE tenant_id = %(tenant_id)s AND name = %(name)s FOR UPDATE"
_ALL = _COLUMNS + " WHERE tenant_id = %(tenant_id)s ORDER BY name COLLATE \"und-x-icu\""


def token_caller(store: Store, context: Context, token: str) -> Caller | None:
    """The caller a live token of the context's tenant acts as, or None for an unknown, revoked or expired one.

    The caller is the context as `token:<id>`, with the token's role and grant, read now. Text
    that is not a token's form is never looked up.
    """
    if not token.startswith(PREFIX) or len(token) > LONGEST:
        return None
    with store.transaction(context) as tx:
        found = tx.fetch_one(_Token, _BY_HASH, {"token_hash": _hash(token)})
        now = tx.now()
    if found is None or found.state(now) != ACTIVE:
        return None
    return Caller(replace(context, actor=f"token:{found.id}"), Role(found.role), found.is_personal_data_allowed)


def revoke_token(store: Store, caller: Caller, name: str) -> bool:
    """Revokes the token `name` for an administrator, at once; False when it was revoked already.

    Raises `NoSuchTokenError` when no token of the tenant has the name.
    """
    require(store, caller, Action.MANAGE_TOKENS)
    with store.transaction(caller.context) as tx:
        found = tx.fetch_one(_Token, _BY_NAME, {"name": name})
        if found is None:
            raise NoSuchTokenError(name)
        if found.revoked_at is not None:
            return False
        tx.update(API_TOKEN, {"id": found.id}, {"revoked_at": tx.now()}, found.row_version)
    return True


def list_tokens(store: Store, caller: Caller) -> list[ListedToken]:
    """The tenant's tokens, sorted by name, each with its state; for an administrator. Never a token or its hash."""
    require(store, caller, Action.MANAGE_TOKENS)
    with store.transaction(caller.context) as tx:
        found = tx.fetch_all(_Token, _ALL)
        now = tx.now()
    return [
        ListedToken(row.name, Role(row.role), row.is_personal_data_allowed, row.expires_at, row.state(now))
        for row in found
    ]
