"""Steps of the server-commands capability: an environment of the scenario's
own, its tokens, and the user's `fcon status`, `runs`, `retry` and
`check --env` (pages/server_commands.py).

Every quoted value is a Name: text with no quote in it, so a step's line never
matches a longer step that starts the same way."""

import parse
from behave import given, register_type, then, when


@parse.with_pattern(r'[^"]+')
def _name(text):
    """A quoted value: any text without a quote."""
    return text


register_type(Name=_name)


def _ok(problem):
    """Fails the step with the page object's reason, when it gave one."""
    assert problem is None, problem


def _server(context):
    """The scenario's environment and server commands."""
    return context.server_commands


# -- Given -----------------------------------------------------------------


@given('an administrator has made the token "{token:Name}" with the {role:Name} role on "{environment:Name}"')
def step_token_made(context, token, role, environment):
    _server(context).start(environment)
    _server(context).own_token(token, role)


# -- When ------------------------------------------------------------------


@when('the user asks for the status of "{environment:Name}" with that token')
def step_status_with_token(context, environment):
    _server(context).status(environment)


@when('a program asks for the status of "{environment:Name}" with that token')
def step_program_status(context, environment):
    _server(context).status(environment, as_json=True)


# -- Then ------------------------------------------------------------------


@then('the answer names the environment "{environment:Name}"')
def step_names_environment(context, environment):
    _ok(_server(context).names_environment(environment))
