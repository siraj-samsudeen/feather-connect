"""Rights, checked in one place (design point 2, ADR 0016).

`RIGHTS` maps each action to the least role it needs, and `require` checks a caller against it,
in the service layer that the dashboard, the API and the command line all call. The role is read
fresh on each request. A refusal is audited against the tenant, as the caller (design point 11).
"""

from dataclasses import dataclass
from enum import StrEnum

from fcon_server.store.context import Context
from fcon_server.store.tables import TENANT
from fcon_server.store.transaction import Store


class Role(StrEnum):
    """A user's role, from the least to the most; each has every right of the ones before it."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    DEVELOPER = "developer"
    ADMINISTRATOR = "administrator"

    @property
    def rank(self) -> int:
        """The role's place, from 0 for a viewer up to the administrator's."""
        return list(Role).index(self)


class Action(StrEnum):
    """Something a caller may be allowed to do, as `RIGHTS` names it."""

    SEE_OVERVIEW = "see the overview"
    MANAGE_USERS = "manage users"
    SEE_SETTINGS = "see settings"
    CHANGE_SETTINGS = "change settings"
    RECORD_CATALOG = "record the catalog"
    # The server commands (server-commands, design decisions 1, 5 and 6).
    SEE_RUNS = "see runs"
    RETRY_TASKS = "retry tasks"
    CHECK_PROJECT = "check a project"
    RUN_QUERY = "run queries"
    MANAGE_TOKENS = "manage API tokens"


RIGHTS = {
    Action.SEE_OVERVIEW: Role.VIEWER,
    Action.MANAGE_USERS: Role.ADMINISTRATOR,
    Action.SEE_SETTINGS: Role.VIEWER,
    Action.CHANGE_SETTINGS: Role.OPERATOR,
    Action.RECORD_CATALOG: Role.DEVELOPER,
    Action.SEE_RUNS: Role.VIEWER,
    Action.RETRY_TASKS: Role.OPERATOR,
    Action.CHECK_PROJECT: Role.DEVELOPER,
    Action.RUN_QUERY: Role.DEVELOPER,
    Action.MANAGE_TOKENS: Role.ADMINISTRATOR,
}


@dataclass(frozen=True)
class Caller:
    """Who asks: the request's or command's context, the role it acts with, and whether it may see personal data.

    `may_see_personal_data` is an API token's grant (server-commands, design decision 1).
    """

    context: Context
    role: Role
    may_see_personal_data: bool = False


class NotAllowedError(Exception):
    """The caller's role is below the one the action needs."""

    def __init__(self, action: Action) -> None:
        super().__init__(f"not allowed to {action}")
        self.action = action

    @property
    def needs(self) -> str:
        """The least role the action needs, as a sentence: "only an operator or above may retry tasks"."""
        least = RIGHTS[self.action]
        article = "an" if least.value[0] in "aeiou" else "a"
        return f"only {article} {least} or above may {self.action}"


def require(store: Store, caller: Caller, action: Action) -> None:
    """Refuses a caller whose role is below the least one `action` needs.

    Raises `NotAllowedError` after writing a `refused` audit record against the tenant, in a
    transaction of its own.
    """
    if caller.role.rank < RIGHTS[action].rank:
        refused = NotAllowedError(action)
        with store.transaction(caller.context) as tx:
            tx.refuse(TENANT, "", str(refused))
        raise refused
