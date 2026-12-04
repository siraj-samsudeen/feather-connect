"""Steps of the running-work capability: workers started with `fcon worker`,
stopped or killed, and seen with `fcon workers` (pages/workers.py).

Every quoted value is a Quoted: text with no quote in it, so a step's line
never matches a longer step that starts the same way."""

import parse
from behave import given, register_type, then, when

from pages.workers import DEFAULT_VERSION, LOOKS_AROUND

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
    _ok(_workers(context).running((package, DEFAULT_VERSION)))


@given('a read of the dataset "{dataset:Quoted}" is waiting to run on "{package:Quoted}" version "{version:Quoted}"')
def step_read_waiting(context, dataset, package, version):
    _ok(_workers(context).ensure_in_catalog(package, version))
    _workers(context).queue_read(dataset, package, version)


@given('the only worker running hosts "{package:Quoted}" version "{version:Quoted}"')
def step_only_worker_hosts(context, package, version):
    _ok(_workers(context).ensure_in_catalog(package, version))
    _ok(_workers(context).running((package, version)))


@given('the source of the dataset "{dataset:Quoted}" holds {count:d} orders')
def step_source_holds(context, dataset, count):
    _ok(_workers(context).in_catalog(dataset, DEFAULT_VERSION, records=count))


@given('a worker hosts "{package:Quoted}" version "{first:Quoted}" and "{other:Quoted}" version "{second:Quoted}"')
def step_worker_hosts_two(context, package, first, other, second):
    pairs = ((package, first), (other, second))
    for pair in pairs:
        _ok(_workers(context).ensure_in_catalog(*pair))
    _ok(_workers(context).running(*pairs))


@given('a read of the dataset "{dataset:Quoted}" is waiting on each version')
def step_read_on_each_version(context, dataset):
    workers = _workers(context)
    for package, version in list(workers.folders):
        workers.queue_read(dataset, package, version)


@given("the read of the dataset \"{dataset:Quoted}\" looks for the product's database address and secret key")
def step_read_looks_around(context, dataset):
    _ok(_workers(context).in_catalog(dataset, DEFAULT_VERSION, behaviour=LOOKS_AROUND))
    _workers(context).queue_read(dataset, dataset, DEFAULT_VERSION)


@given("the developer has changed the package's code without recording it")
def step_code_changed(context):
    _workers(context).change_code()


# -- When ------------------------------------------------------------------


@when('the operator starts a worker for the package "{package:Quoted}"')
def step_start_worker(context, package):
    _workers(context).start(package)


@when("the operator looks at the list of workers")
def step_look_at_list(context):
    _workers(context).look_at_list()


@when("the worker runs them")
def step_worker_runs_them(context):
    """The worker is running already: it takes the waiting reads by itself."""


@when("a worker runs the read")
def step_a_worker_runs_read(context):
    package, _version, _task = _workers(context).last_read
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


@then('it says no worker hosts "{package:Quoted}" version "{version:Quoted}"')
def step_says_unhosted(context, package, version):
    _ok(_workers(context).says_unhosted(package, version))


@then("the read is still waiting")
def step_read_still_waiting(context):
    _ok(_workers(context).still_waiting(_workers(context).last_read[2]))


@then("the read ends done, having read {count:d} records")
def step_read_done_count(context, count):
    task_id = _workers(context).last_read[2]
    _ok(_workers(context).ended_done(task_id))
    read = _workers(context).records_read(task_id)
    assert read == count, "the read's count of records read is %r, not %d" % (read, count)


@then("the {count:d} records are stored, ready to be sealed")
def step_records_stored(context, count):
    stored = _workers(context).stored_records(_workers(context).last_read[0])
    assert len(stored) == count, "%d records stored, not %d: %r" % (len(stored), count, stored)


@then("each read ends done, read by the code of its own version")
def step_each_read_own_version(context):
    workers = _workers(context)
    for task_id in workers.tasks.values():
        _ok(workers.ended_done(task_id))
    package = workers.last_read[0]
    expected = {version: workers.records_of(package, version) for (each, version) in workers.tasks if each == package}
    read_by = workers.read_by_versions(package)
    assert read_by == expected, "records read by each version's code: %r, expected %r" % (read_by, expected)


@then("the read ends done, recording that it found neither")
def step_found_neither(context):
    workers = _workers(context)
    _ok(workers.ended_done(workers.last_read[2]))
    found = workers.found_in_environment(workers.last_read[0])
    assert found == (False, False), "the package's code found (a database address, a secret key): %r" % (found,)


@then("the worker does not start")
def step_did_not_start(context):
    _ok(_workers(context).did_not_start())


@then('it says the code of "{package:Quoted}" differs from version "{version:Quoted}" in the catalog, '
      "and to record it first")  # fmt: skip
def step_says_code_differs(context, package, version):
    _ok(_workers(context).says_code_differs(package, version))
