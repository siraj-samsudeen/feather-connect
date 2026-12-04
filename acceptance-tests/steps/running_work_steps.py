"""Steps of the running-work capability: workers started with `fcon worker`,
stopped or killed, and seen with `fcon workers` (pages/workers.py).

Every quoted value is a Quoted: text with no quote in it, so a step's line
never matches a longer step that starts the same way."""

import parse
from behave import given, register_type, then, when

from pages.workers import DEFAULT_VERSION

HALF_A_MINUTE_S = 30


@parse.with_pattern(r'[^"]+')
def _quoted(text):
    """A quoted value: any text without a quote."""
    return text


register_type(Quoted=_quoted)


def _ok(problem):
    """Fails the step with the page object's reason, when it gave one."""
    assert problem is None, problem


def _workers(context):
    """The scenario's workers page object."""
    return context.workers


# -- Given -----------------------------------------------------------------


@given('the package "{package:Quoted}" version "{version:Quoted}" is in the catalog')
def step_in_catalog(context, package, version):
    _ok(_workers(context).in_catalog(package, version))


@given('a worker for the package "{package:Quoted}" is running')
def step_worker_running(context, package):
    _ok(_workers(context).in_catalog(package, DEFAULT_VERSION))
    _ok(_workers(context).running(package))


@given("the developer has changed the package's code without recording it")
def step_code_changed(context):
    _workers(context).change_code()


# -- When ------------------------------------------------------------------


@when('the operator starts a worker for the package "{package:Quoted}"')
def step_start_worker(context, package):
    _workers(context).start(package)


@when("the worker's process is killed without warning")
def step_kill_worker(context):
    _workers(context).kill()


# -- Then ------------------------------------------------------------------


@then('the list of workers shows one worker hosting "{package:Quoted}" version "{version:Quoted}"')
def step_one_worker_hosting(context, package, version):
    _ok(_workers(context).shows_one_worker_hosting(package, version))


@then("it was last heard from within the last half minute")
def step_heard_from(context):
    _ok(_workers(context).heard_from_within(HALF_A_MINUTE_S))


@then("half a minute later the list of workers shows that worker as gone")
def step_shown_gone(context):
    _ok(_workers(context).shown_gone())


@then("the worker does not start")
def step_did_not_start(context):
    _ok(_workers(context).did_not_start())


@then('it says the code of "{package:Quoted}" differs from version "{version:Quoted}" in the catalog, '
      "and to record it first")  # fmt: skip
def step_says_code_differs(context, package, version):
    _ok(_workers(context).says_code_differs(package, version))
