"""The operator's workers: `fcon worker --package <dir>` started in the
background, stopped or killed, and `fcon workers --json` read back. The
running-work scenarios.

A scenario's package is a small flow package this page object writes into a
folder of the scenario's own (`<package>-<version>/`, laid out as `fcon new`
lays out a project: `pyproject.toml` naming the package and its version,
`fcon.toml`, `src/<module>/`). Its dataset's source holds a given number of
records and behaves as the scenario says: it reads, hangs, crashes its host,
reads slowly, or records what it finds in its environment. Each record names
the version whose code read it. The package's definitions file is written by
the flow library from that code (`fcon_sdk.write_catalog`) and recorded with
`fcon catalog record`, through the catalog's page object, on the scenario's
own database; every worker of the scenario runs on that database.

The commands, their flags, the JSON answer's keys and every text the steps
rely on live here; the steps only ask questions.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from pages.database_commands import Result
from support import stack

# The commands and their flags.
WORKER = "worker"
WORKERS = "workers"
PACKAGE_FLAG = "--package"
JSON_FLAG = "--json"
DATABASE_SETTING = "FCON_DATABASE_URL"
REFUSED_EXIT = 2  # the error helper's exit code for a problem only a person can fix

# `fcon workers --json`: {"workers": [...], "unhosted": [...]}.
WORKERS_KEY = "workers"
WORKER_ID = "id"
CODE_VERSION = "code_version"
HOSTS = "hosts"
HOST_PACKAGE = "package"
HOST_VERSION = "version"
LAST_HEARD_FROM = "last_heard_from"  # ISO 8601, with its offset
GONE = "gone"
UNHOSTED_KEY = "unhosted"  # package versions queued reads need and no live worker hosts
UNHOSTED_PACKAGE = "package"
UNHOSTED_VERSION = "version"

# What a worker refusing changed code says.
CODE_DIFFERS = "error: the code of %s differs from version %s in the catalog."
RECORD_IT_FIRST = "Record it first"

# How long the page object waits: a worker's first start may sync uv's environment.
START_TIMEOUT_S = stack.COMMAND_TIMEOUT_S
POLL_S = 1.0
GONE_AFTER_S = 30  # silent for three heartbeats of 10 s
GONE_MARGIN_S = 15  # a heartbeat's period, and the listing's own time

# The test package's behaviours, as the scenarios name them.
READS, HANGS, CRASHES, SLOW, LOOKS_AROUND = "reads", "hangs", "crashes", "slow", "looks-around"
SLOW_BLOCK_S = 2
DATABASE_ADDRESS_FIELD = "found_database_address"
SECRET_KEY_FIELD = "found_secret_key"
CODE_FIELD = "read_by_version"
DEFAULT_VERSION = "1.0"  # the version of "a worker for the package" when the words name none

_PYPROJECT = """[project]
name = "%(package)s"
version = "%(version)s"
description = "A test package of the acceptance suite."
requires-python = ">=3.14"
dependencies = ["fcon-sdk"]
"""

_FCON_TOML = "contract = 1\n"

_INIT = '"""The test package %(package)s, written by the acceptance suite."""\n'

_MODULE = '''"""The dataset %(dataset)s of the test package %(package)s %(version)s.

Its source holds %(records)d records and %(behaviour)s; each record names the
version whose code read it.
"""

import os
import time

import fcon_sdk as fc
from fcon_sdk.testing import MemoryDestination, MemorySource

VERSION = "%(version)s"
BEHAVIOUR = "%(behaviour)s"
RECORDS = [{"id": number, "%(code_field)s": VERSION} for number in range(1, %(records)d + 1)]


def _found(name):
    """Whether this process can see the setting `name`, or any value naming a Postgres address."""
    return name in os.environ or any(value.startswith("postgres") for value in os.environ.values())


class ScenarioSource(MemorySource):
    """The records, read as BEHAVIOUR says."""

    def read(self, ctx, pos, partition=None):
        """Hangs, crashes its process, or reads each block (slowly, or with what it found)."""
        if BEHAVIOUR == "%(hangs)s":
            while True:
                time.sleep(1)
        if BEHAVIOUR == "%(crashes)s":
            os._exit(70)
        for block in super().read(ctx, pos, partition):
            if BEHAVIOUR == "%(slow)s":
                time.sleep(%(slow_s)d)
            if BEHAVIOUR == "%(looks_around)s":
                for record in block.records:
                    record["%(database_field)s"] = _found("FCON_DATABASE_URL")
                    record["%(secret_field)s"] = "FCON_SECRET_KEY" in os.environ
            yield block


records = fc.Dataset(
    "%(dataset)s",
    source=ScenarioSource(RECORDS, key="id", block_size=1 if BEHAVIOUR == "%(slow)s" else 100),
    key="id",
    change=fc.Full(),
)
flow = fc.Flow("%(dataset)s-copy", records, to=[MemoryDestination("%(dataset)s-copy-destination")])
'''

# What "the developer has changed the package's code" adds: one more dataset.
_CHANGE = '''

returns = fc.Dataset("returns", source=MemorySource([], key="id"), key="id", change=fc.Full())
'''

# The engine's work and the stored records, through the product's own functions.
ENGINE_WORK = stack.ACCEPTANCE / "support" / "engine_work.py"

# A task's row (#43's fcon.task), and the read's counts this change adds to it.
WAITING_STATES = ("queued",)  # waiting to run: no worker has claimed it
ENDED_STATES = ("done", "failed", "cancelled")
DONE = "done"
READ_COUNT_COLUMN = "records_read"  # records read, on the task, written at its end
READ_ENDS_WITHIN_S = 90  # a worker's start (uv may sync), its host's start, and the read

_TASK = "SELECT state FROM fcon.task WHERE id = %(id)s"
_READ_COUNT = "SELECT " + READ_COUNT_COLUMN + " FROM fcon.task WHERE id = %(id)s"
_LAST_ERROR = """
    SELECT error_message FROM fcon.task_attempt WHERE task_id = %(id)s ORDER BY attempt DESC, ended_at DESC LIMIT 1
"""

_CATALOG_SCRIPT = """
import sys
import fcon_sdk as fc

fc.write_catalog(sys.argv[1], fc.import_declarations(sys.argv[2]), package=sys.argv[3], version=sys.argv[4])
"""


def _module(package):
    """The package's import name: "shop-flows" -> "shop_flows"."""
    return package.replace("-", "_")


class Workers:
    """The scenario's packages and workers, and what `fcon workers` lists."""

    def __init__(self, world, catalog):
        self.world = world
        self.catalog = catalog
        self._parent = None
        self.folders = {}  # ("orders", "1.0") -> the folder written for that package version
        self.latest = {}  # "orders" -> the version written last
        self.record_counts = {}  # ("orders", "1.0") -> the records its source holds
        self.tasks = {}  # ("orders", "1.0") -> the latest read task queued on that version
        self.last_read = None  # (package, version, task id) of the latest read queued
        self.process = None  # the latest worker started
        self.log = None  # where it writes what it prints
        self.exit_code = None
        self.worker_id = None  # the worker the scenario watches
        self.listing = None  # the latest `fcon workers --json`
        self._processes = []

    # -- the scenario's packages ---------------------------------------------

    def _scenario_folder(self):
        """The scenario's own folder: its packages, definitions files and workers' output."""
        if self._parent is None:
            self._parent = Path(tempfile.mkdtemp(prefix="fcon-workers-"))
        return self._parent

    def write_package(self, package, version, records=3, behaviour=READS):
        """The package version's folder, its dataset (named as the package)
        holding `records` records and doing what `behaviour` says."""
        folder = self._scenario_folder() / ("%s-%s" % (package, version))
        names = {
            "package": package, "version": version, "dataset": package, "records": records,
            "behaviour": behaviour, "hangs": HANGS, "crashes": CRASHES, "slow": SLOW,
            "looks_around": LOOKS_AROUND, "slow_s": SLOW_BLOCK_S, "code_field": CODE_FIELD,
            "database_field": DATABASE_ADDRESS_FIELD, "secret_field": SECRET_KEY_FIELD,
        }  # fmt: skip
        code = folder / "src" / _module(package)
        code.mkdir(parents=True, exist_ok=True)
        (folder / "pyproject.toml").write_text(_PYPROJECT % names, encoding="utf-8")
        (folder / "fcon.toml").write_text(_FCON_TOML, encoding="utf-8")
        (code / "__init__.py").write_text(_INIT % names, encoding="utf-8")
        (code / "datasets.py").write_text(_MODULE % names, encoding="utf-8")
        self.folders[(package, version)] = folder
        self.latest[package] = version
        self.record_counts[(package, version)] = records
        return folder

    def records_of(self, package, version):
        """How many records that package version's source holds."""
        return self.record_counts[(package, version)]

    def _workspace_python(self, script, arguments, env, stdin_text=""):
        """`uv run --project <repo> python <script> <arguments>`: the workspace's
        Python, with the flow library and the product; its finished process."""
        command = [shutil.which("uv") or "uv", "run", "--project", str(stack.REPO_ROOT), "python", str(script),
                   *arguments]  # fmt: skip
        env = stack.fcon_environment({"PYTHONIOENCODING": "utf-8", **env})
        return subprocess.run(  # noqa: S603 - our own uv, our own script
            command, cwd=str(self._scenario_folder()), env=env, input=stdin_text, capture_output=True,
            text=True, encoding="utf-8", timeout=stack.COMMAND_TIMEOUT_S)  # fmt: skip

    def _definitions(self, package, version):
        """The package version's definitions, written by the flow library from its code."""
        folder = self.folders[(package, version)]
        path = self._scenario_folder() / ("%s-%s.definitions.json" % (package, version))
        script = self._scenario_folder() / "write_definitions.py"
        script.write_text(_CATALOG_SCRIPT, encoding="utf-8")
        done = self._workspace_python(script, [str(path), _module(package), package, version],
                                      {"PYTHONPATH": str(folder / "src")})  # fmt: skip
        if done.returncode != 0:
            raise AssertionError("the flow library did not write the definitions of %s %s:\n%s%s"
                                 % (package, version, done.stdout, done.stderr))  # fmt: skip
        return json.loads(path.read_text(encoding="utf-8"))

    def in_catalog(self, package, version, records=3, behaviour=READS):
        """The package version written and recorded in the catalog; None, or why not."""
        self.write_package(package, version, records, behaviour)
        result = self.catalog.record(self._definitions(package, version))
        return None if result.ended_well() else "%s %s was not recorded: %r" % (package, version, result)

    def ensure_in_catalog(self, package, version):
        """The package version in the catalog, unless the scenario has written it already; None, or why not."""
        return None if (package, version) in self.folders else self.in_catalog(package, version)

    def change_code(self):
        """The developer's change to the latest package version's code, not recorded."""
        package = next(reversed(self.latest))
        folder = self.folders[(package, self.latest[package])]
        with (folder / "src" / _module(package) / "datasets.py").open("a", encoding="utf-8") as file:
            file.write(_CHANGE)

    # -- a worker ---------------------------------------------------------------

    def _settings(self):
        """A worker's settings: the scenario's database and the run's secret key."""
        return {DATABASE_SETTING: self.world.scenario_database, stack.SECRET_KEY_SETTING: stack.SECRET_KEY}

    def start(self, *packages):
        """A worker for the latest version written of each package."""
        return self.start_versions(*((package, self.latest[package]) for package in packages))

    def start_versions(self, *package_versions):
        """`fcon worker --package <dir> ...` for each (package, version), in the background, its output in a file."""
        arguments = [WORKER]
        for package_version in package_versions:
            arguments += [PACKAGE_FLAG, str(self.folders[package_version])]
        command = [shutil.which("uv") or "uv", "run", "--project", str(stack.REPO_ROOT), "fcon", *arguments]
        own_group = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if sys.platform == "win32"
            else {"start_new_session": True}
        )
        self.log = self._scenario_folder() / ("worker-%d.log" % len(self._processes))
        with self.log.open("wb") as output:
            self.process = subprocess.Popen(  # noqa: S603 - our own uv, our own command
                command, cwd=str(self._scenario_folder()), env=stack.fcon_environment(self._settings()),
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, **own_group)  # fmt: skip
        stack.track(self.process, "fcon " + " ".join(arguments))
        self._processes.append(self.process)
        self.exit_code = None
        self.world.screen.note("$ fcon %s   (in the background)" % " ".join(arguments))
        return self.process

    def output(self):
        """What the latest worker printed so far."""
        if self.log is None or not self.log.exists():
            return ""
        return self.log.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")

    def _ended(self, timeout_s):
        """The latest worker's exit code once it ended, within timeout_s; None while it runs."""
        try:
            self.exit_code = self.process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return None
        stack.forget(self.process)
        return self.exit_code

    def kill(self):
        """The worker's whole process tree killed, without warning."""
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], check=False, capture_output=True)  # noqa: S603, S607
        else:
            os.killpg(self.process.pid, signal.SIGKILL)  # the group: the worker and its hosts
        self.process.wait(timeout=15)
        stack.forget(self.process)
        self.world.screen.note("the worker's process killed without warning")

    def ask_to_stop(self):
        """A stop signal, as an operator's Ctrl+C or the container's stop gives it."""
        if sys.platform == "win32":
            self.process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(self.process.pid, signal.SIGTERM)
        self.world.screen.note("the worker asked to stop")

    def close(self):
        """Every worker of the scenario stopped, its package folders removed."""
        for process in self._processes:
            stack.stop(process)
        if self._parent is not None:
            shutil.rmtree(self._parent, ignore_errors=True)

    # -- the list of workers --------------------------------------------------

    def list_workers(self):
        """`fcon workers --json`: its parsed answer, or None and the result."""
        process = stack.start_fcon([WORKERS, JSON_FLAG], self._settings())
        code, out, err, timed_out = stack.finish_fcon(process)
        result = Result("%s %s" % (WORKERS, JSON_FLAG), code, out, err, timed_out)
        self.world.screen.command("fcon " + result.command, out + err, code)
        try:
            self.listing = json.loads(out) if result.ended_well() else None
        except ValueError:
            self.listing = None
        return self.listing, result

    def _hosts(self, worker):
        """The (package, version) pairs a listed worker hosts."""
        return [(host[HOST_PACKAGE], host[HOST_VERSION]) for host in worker[HOSTS]]

    def _live(self, listing):
        """The listed workers not shown as gone."""
        return [worker for worker in listing[WORKERS_KEY] if not worker[GONE]]

    def _wait_for(self, found, timeout_s, what):
        """Lists the workers until found(listing) is true; None, or why it never was."""
        deadline = time.monotonic() + timeout_s
        listing, result = None, None
        while True:
            if self.process is not None and self.process.poll() is not None and self.worker_id is None:
                return "the worker ended (exit %s) before %s:\n%s" % (self.process.returncode, what, self.output())
            listing, result = self.list_workers()
            if listing is not None and found(listing):
                return None
            if time.monotonic() > deadline:
                return "after %d s, not %s; the last list: %r\nthe worker printed:\n%s" % (
                    timeout_s, what, result, self.output())  # fmt: skip
            time.sleep(POLL_S)

    def shows_one_worker_hosting(self, package, version):
        """Why the list does not come to show one live worker hosting that version, if it does not."""

        def found(listing):
            live = self._live(listing)
            return len(live) == 1 and (package, version) in self._hosts(live[0])

        why = self._wait_for(found, START_TIMEOUT_S, "one worker hosting %s %s" % (package, version))
        if why is None:
            self.worker_id = self._live(self.listing)[0][WORKER_ID]
        return why

    def running(self, *package_versions):
        """A worker started for these (package, version) pairs, and seen hosting them; None, or why not."""
        self.start_versions(*package_versions)

        def found(listing):
            live = self._live(listing)
            return len(live) == 1 and set(package_versions) <= set(self._hosts(live[0]))

        why = self._wait_for(found, START_TIMEOUT_S, "one worker hosting %r" % (package_versions,))
        if why is None:
            self.worker_id = self._live(self.listing)[0][WORKER_ID]
        return why

    def heard_from_within(self, seconds):
        """Why the watched worker was not last heard from within `seconds`, if it was not."""
        worker = next(each for each in self.listing[WORKERS_KEY] if each[WORKER_ID] == self.worker_id)
        heard = datetime.fromisoformat(worker[LAST_HEARD_FROM])
        ago = (datetime.now(UTC) - heard).total_seconds()
        return None if -5 <= ago <= seconds else "last heard from %.1f s ago: %r" % (ago, worker)

    def shown_gone(self):
        """Why the watched worker is not shown as gone within half a minute and a heartbeat, if it is not."""

        def found(listing):
            return any(each[WORKER_ID] == self.worker_id and each[GONE] for each in listing[WORKERS_KEY])

        return self._wait_for(found, GONE_AFTER_S + GONE_MARGIN_S, "worker %s shown as gone" % self.worker_id)

    def says_unhosted(self, package, version):
        """Why the latest list does not say no worker hosts that version, if it does not."""
        listing = self.listing
        if listing is None:
            return "the workers could not be listed"
        unhosted = [(each[UNHOSTED_PACKAGE], each[UNHOSTED_VERSION]) for each in listing[UNHOSTED_KEY]]
        return None if (package, version) in unhosted else "%s %s is not among %r: %r" % (
            package, version, unhosted, listing)  # fmt: skip

    def look_at_list(self):
        """The operator lists the workers."""
        return self.list_workers()

    # -- reads, queued and ended ------------------------------------------------

    def _engine_work(self, what, asked):
        """support/engine_work.py: what it answered, as JSON."""
        asked = {"database_url": self.world.scenario_database, **asked}
        done = self._workspace_python(ENGINE_WORK, [what], {}, json.dumps(asked))
        if done.returncode != 0:
            raise AssertionError("engine_work.py %s failed:\n%s%s" % (what, done.stdout, done.stderr))
        return json.loads(done.stdout)

    def queue_read(self, dataset, package, version):
        """A read of the package's dataset, waiting to run on that version: its task's id."""
        if dataset != package:
            raise AssertionError("the test package's dataset is named as the package: %s, not %s" % (package, dataset))
        task_id = self._engine_work("queue-read", {"package": package, "version": version})["task_id"]
        self.tasks[(package, version)] = task_id
        self.last_read = (package, version, task_id)
        self.world.screen.note("a read of %s waiting to run on %s %s (task %s)" % (package, package, version, task_id))
        return task_id

    def _query(self, query, task_id):
        """One row of a plain read on the scenario's database, about that task."""
        with psycopg.connect(self.world.scenario_database, autocommit=True) as connection:
            return connection.execute(query, {"id": task_id}).fetchone()

    def task_state(self, task_id):
        """The task's state, as its row holds it now."""
        return self._query(_TASK, task_id)[0]

    def still_waiting(self, task_id):
        """Why the task is no longer waiting to run, if it is not."""
        state = self.task_state(task_id)
        return None if state in WAITING_STATES else "the read is %s, not waiting" % state

    def ended_done(self, task_id):
        """Why the task did not end done within the time a read takes, if it did not."""
        deadline = time.monotonic() + READ_ENDS_WITHIN_S
        state = self.task_state(task_id)
        while state not in ENDED_STATES and time.monotonic() < deadline and self.process.poll() is None:
            time.sleep(POLL_S)
            state = self.task_state(task_id)
        if state == DONE:
            return None
        error = self._query(_LAST_ERROR, task_id)
        return "the read is %s, waited %d s at most (last error: %s); the worker printed:\n%s" % (
            state, READ_ENDS_WITHIN_S, error[0] if error else None, self.output())  # fmt: skip

    def records_read(self, task_id):
        """The read's count of records read, as its task holds it."""
        return self._query(_READ_COUNT, task_id)[0]

    def stored_records(self, package):
        """The records stored in the open versions of the package's dataset: read, ready to be sealed."""
        return self._engine_work("stored", {"package": package})["records"]

    def read_by_versions(self, package):
        """How many stored records each version's code read: {"1.0": 3, ...}."""
        counts = {}
        for record in self.stored_records(package):
            counts[record.get(CODE_FIELD)] = counts.get(record.get(CODE_FIELD), 0) + 1
        return counts

    def found_in_environment(self, package):
        """What the package's code found, over every stored record: (a database address?, a secret key?)."""
        records = self.stored_records(package)
        if not records:
            raise AssertionError("no records stored for %s" % package)
        return (any(record.get(DATABASE_ADDRESS_FIELD) for record in records),
                any(record.get(SECRET_KEY_FIELD) for record in records))  # fmt: skip

    # -- a worker that does not start ----------------------------------------

    def did_not_start(self):
        """Why the latest worker did not end, refusing, without ever being listed, if it did not."""
        code = self._ended(START_TIMEOUT_S)
        if code is None:
            return "the worker is still running after %d s:\n%s" % (START_TIMEOUT_S, self.output())
        listing, result = self.list_workers()
        if listing is None:
            return "the workers could not be listed: %r" % result
        if listing[WORKERS_KEY]:
            return "a worker was listed: %r" % listing
        return None if code == REFUSED_EXIT else "expected exit %d, got %s:\n%s" % (REFUSED_EXIT, code, self.output())

    def says_code_differs(self, package, version):
        """Why the worker did not say the package's code differs from the recorded version, if it did not."""
        output = self.output()
        missing = [text for text in (CODE_DIFFERS % (package, version), RECORD_IT_FIRST) if text not in output]
        if missing or "Traceback" in output:
            return "missing %r (or a traceback) in what the worker printed:\n%s" % (missing, output)
        return None
