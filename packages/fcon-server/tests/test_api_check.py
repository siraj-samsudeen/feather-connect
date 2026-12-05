"""Checking a project against an environment through the API (server-commands, design decision 6).

The command line sends the project's catalog, as `fcon build` writes it, and the names of the
settings the project gives values; the server answers findings in the project commands' form:
`name-taken` for a name another package declares there, `setting-without-value` for a declared
setting with no default, no project value and no operator value there. For a developer.
"""

import secrets
from collections.abc import Callable
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from fcon_server.store.context import Context
from fcon_server.store.tables import CATALOG_ENTRY, OPERATOR_SETTING, PACKAGE_VERSION
from fcon_server.store.transaction import Store
from fcon_server.users.rights import Role
from fcon_server.users.tenant import request_tenant

pytestmark = pytest.mark.database

DEFAULT = Context(request_tenant(), "system:test", "test-check")
type MakeToken = Callable[..., str]


def a_package() -> str:
    return f"shop-{secrets.token_hex(3)}"


def region(*, required: bool = True) -> dict[str, object]:
    """A source's settings schema with one text setting, `region`, with no default when `required`."""
    return {
        "title": "ShopSettings",
        "type": "object",
        "properties": {"region": {"type": "string"} if required else {"type": "string", "default": "eu"}},
        "required": ["region"] if required else [],
    }


def catalog(package: str, schema: dict[str, object] | None = None) -> dict[str, object]:
    """A package version declaring the flow orders-sync and the dataset orders, its source's settings `schema`."""
    return {
        "package": package,
        "version": "1.0",
        "flows": [{"name": f"{package}.orders-sync", "dataset": f"{package}.orders", "routes": [], "settings": {}}],
        "datasets": [
            {
                "name": f"{package}.orders",
                "source": {"class": "shop.Shop", "described": {}, "settings_schema": schema, "implements": []},
                "settings": {},
            }
        ],
        "routes": [],
    }


def declared(store: Store, package: str, name: str, kind: str = "dataset") -> UUID:
    """Puts an entry `name` of the package `package` in the catalog of the tenant `default`; gives its id."""
    with store.transaction(DEFAULT) as tx:
        version = tx.insert(PACKAGE_VERSION, {"package": package, "version": "1.0", "checksum": "0" * 64})
        entry = tx.insert(
            CATALOG_ENTRY,
            {"kind": kind, "name": name, "package": package, "package_version_id": version["id"], "is_in_code": True},
        )
    assert isinstance(entry["id"], UUID)
    return entry["id"]


def check(api: TestClient, token: str, body: dict[str, object]) -> list[dict[str, str]]:
    answer = api.post("/api/v1/check", json=body, headers={"Authorization": f"Bearer {token}"})
    assert answer.status_code == 200, answer.text
    return answer.json()["findings"]


def test_a_project_with_nothing_wrong_has_no_finding(api: TestClient, make_token: MakeToken):
    assert check(api, make_token(Role.DEVELOPER), {"catalog": catalog(a_package()), "settings": {}}) == []


def test_a_name_another_package_declares_is_taken(api: TestClient, make_token: MakeToken, store: Store):
    package, other = a_package(), a_package()
    declared(store, other, f"{package}.orders")

    findings = check(api, make_token(Role.DEVELOPER), {"catalog": catalog(package)})

    assert findings == [
        {
            "level": "error",
            "code": "name-taken",
            "where": f"dataset {package}.orders",
            "message": f"{package}.orders is already declared by {other} on staging",
            "fix": f"Give it another name: on staging the name is {other}'s.",
        }
    ]


def test_the_projects_own_names_are_not_taken(api: TestClient, make_token: MakeToken, store: Store):
    package = a_package()
    declared(store, package, f"{package}.orders")

    assert check(api, make_token(Role.DEVELOPER), {"catalog": catalog(package)}) == []


def test_a_setting_with_no_value_anywhere_is_found(api: TestClient, make_token: MakeToken):
    findings = check(api, make_token(Role.DEVELOPER), {"catalog": catalog(a_package(), region())})

    assert findings == [
        {
            "level": "error",
            "code": "setting-without-value",
            "where": "ShopSettings.region",
            "message": "region has no value on staging",
            "fix": "Give it a default in the code or a value in fcon.toml, or ask an operator of staging to set it.",
        }
    ]


def test_a_setting_the_project_gives_a_value_is_not_found(api: TestClient, make_token: MakeToken):
    package = a_package()
    body: dict[str, object] = {"catalog": catalog(package, region()), "settings": {f"{package}.orders": ["region"]}}

    assert check(api, make_token(Role.DEVELOPER), body) == []


def test_a_setting_with_a_default_is_not_found(api: TestClient, make_token: MakeToken):
    assert check(api, make_token(Role.DEVELOPER), {"catalog": catalog(a_package(), region(required=False))}) == []


def test_a_setting_an_operator_set_there_is_not_found(api: TestClient, make_token: MakeToken, store: Store):
    package = a_package()
    entry = declared(store, package, f"{package}.orders")
    with store.transaction(DEFAULT) as tx:
        tx.insert(OPERATOR_SETTING, {"entry_id": entry, "setting": "region", "value": "eu"})

    assert check(api, make_token(Role.DEVELOPER), {"catalog": catalog(package, region())}) == []


def test_a_setting_an_operator_cleared_is_found(api: TestClient, make_token: MakeToken, store: Store):
    package = a_package()
    entry = declared(store, package, f"{package}.orders")
    with store.transaction(DEFAULT) as tx:
        tx.insert(OPERATOR_SETTING, {"entry_id": entry, "setting": "region", "value": None})

    findings = check(api, make_token(Role.DEVELOPER), {"catalog": catalog(package, region())})

    assert [each["code"] for each in findings] == ["setting-without-value"]


def test_a_routes_destination_settings_are_checked_too(api: TestClient, make_token: MakeToken):
    package = a_package()
    body = catalog(package) | {
        "routes": [
            {
                "name": f"{package}.orders-to-crm",
                "flow": f"{package}.orders-sync",
                "dataset": f"{package}.orders",
                "destination": {"class": "shop.Crm", "described": {}, "settings_schema": region()},
            }
        ]
    }

    findings = check(api, make_token(Role.DEVELOPER), {"catalog": body})

    assert [each["where"] for each in findings] == ["ShopSettings.region"]


@pytest.mark.parametrize("role", [Role.VIEWER, Role.OPERATOR])
def test_only_a_developer_checks_a_project(api: TestClient, make_token: MakeToken, role: Role):
    answer = api.post(
        "/api/v1/check", json={"catalog": catalog(a_package())}, headers={"Authorization": f"Bearer {make_token(role)}"}
    )

    assert (answer.status_code, answer.json()["error"]["code"]) == (403, "not-allowed")


@pytest.mark.parametrize(
    "body",
    [{}, {"catalog": {"package": "Not A Name"}}, {"catalog": catalog("shop"), "settings": {"shop.orders": "region"}}],
    ids=["no-catalog", "not-definitions", "settings-not-lists"],
)
def test_a_check_takes_a_catalog_and_the_projects_settings(
    api: TestClient, make_token: MakeToken, body: dict[str, object]
):
    answer = api.post("/api/v1/check", json=body, headers={"Authorization": f"Bearer {make_token(Role.DEVELOPER)}"})

    assert (answer.status_code, answer.json()["error"]["code"]) == (422, "bad-request")
