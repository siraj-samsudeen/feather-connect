"""A developer's tests of a flow, written with the flow library's test kit: the
flow-testing scenarios.

A scenario's words say what the developer's test does; this page object turns
them into a project of the scenario's own, written in a folder of its own: the
flow as the developer wrote it (`shop_flows/flows.py`, with its real-looking
source and warehouse), a `conftest.py` that turns the kit's fixtures on, and one
test file. Then it runs pytest on that project with the workspace's Python and
flow library (`uv run --project <repo> python -m pytest`), the way the developer
does. A flow's test writes what it saw (what "dw" received, what was set aside,
the holds, the ledger, the deliveries, the clock) as JSON to a file; a
connector-kit test passes or fails with the kit's own message. Every code text
and phrase the steps rely on lives here.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from support import stack

TIMEOUT_S = stack.COMMAND_TIMEOUT_S
TEST_FILE = "test_orders_sync.py"
SEEN_FILE = "seen.json"
NO_REAL_WAIT_S = 20  # a run that waited on its own clock takes seconds at most, never the minutes it waited

# The phrases of the kit, as the scenarios say them.
AT_TIMES = "%s is at %s %d times"
LOST_AFTER = "%s is lost when the read resumes after %s"

_CONFTEST = '''"""The project's test set-up: the flow library's test kit."""

pytest_plugins = ["fcon_sdk.testing.plugin"]
'''

# The scenario's flows module, as a developer writes it: the real connectors' names only.
_FLOWS = '''"""The shop's flows, as a developer writes them."""
import fcon_sdk as fc


class ShopDatabase(fc.Source):
    def __init__(self, table):
        self.table = table

    def read(self, ctx, pos, partition=None):
        raise RuntimeError("the test should give its own records")


class Warehouse(fc.Destination):
    repeat_safe = "update_by_key"

    def write_each(self, ctx, change):
        raise RuntimeError("the test should give its own warehouse")


orders = fc.Dataset("orders", source=ShopDatabase("shop.orders"), key="order_id", change=%(change)s)
flow = fc.Flow("%(flow)s", orders, to=[Warehouse("%(destination)s")])
'''

# A flow's test: memory records in, the runs the scenario asks for, what it saw out.
_FLOW_TEST = '''"""The test of the flow, with the kit's memory source and warehouse."""
import json
import time
from datetime import timedelta
from decimal import Decimal

from fcon_sdk.testing import Faults, MemoryDestination, MemorySource

from shop_flows.flows import flow


def order(order_id, total="12.00", updated_at=1):
    return {"order_id": order_id, "total": Decimal(total), "updated_at": updated_at}


def test_orders_sync(fcon_engine, fcon_clock):
    source = MemorySource([%(orders)s], key="order_id"%(cursor)s)
    dw = MemoryDestination("%(destination)s", Faults(%(faults)s))
    started_at, started = time.monotonic(), fcon_clock.now()
%(steps)s
    seen = {
        "received": [[change.op, change.key] for change in result.received("%(destination)s")],
        "set_aside": [[each.key, each.reason] for each in result.set_aside("%(destination)s")],
        "holds": [[each.key, each.op] for each in result.holds("%(destination)s")],
        "ledger": [[each.attempt, each.key, each.idem_key] for each in result.ledger("%(destination)s")],
        "deliveries": [[each.state, each.reason] for each in result.deliveries("%(destination)s")],
        "clock_moved_s": (fcon_clock.now() - started).total_seconds(),
        "real_s": time.monotonic() - started_at,
    }
    with open("%(seen)s", "w", encoding="utf-8") as file:
        json.dump(seen, file)
'''

_RUN = '    result = fcon_engine.run(flow, sources={"orders": source}, destinations={"%(destination)s": dw})\n'

# A connector kit's test of the developer's own destination.
_DESTINATION_TEST = '''"""The connector kit's check of the team's own destination."""
import fcon_sdk as fc
from fcon_sdk.testing import %(check)s


class Crm(fc.Destination):
    repeat_safe = "update_by_key"

    def __init__(self, name):
        super().__init__(name)
        self.rows = []

    def write_each(self, ctx, change):
%(write)s        return fc.Outcome("applied")


def test_the_crm_is_safe_to_send_to_again():
    crm = Crm("%(destination)s")
    orders = [{"order_id": each} for each in (%(orders)s)]
    %(check)s(crm, orders, lambda: [row["order_id"] for row in crm.rows], key="order_id")
'''

_ADDS_A_COPY = '''        self.rows.append({"order_id": change.key, **change.record})
'''
_UPDATES_BY_KEY = '''        self.rows = [row for row in self.rows if str(row["order_id"]) != change.key]
        self.rows.append({"order_id": change.key, **change.record})
'''

# A connector kit's test of the developer's own source.
_SOURCE_TEST = '''"""The connector kit's check of the team's own source."""
import fcon_sdk as fc
from fcon_sdk.testing import check_source_resumes


class Shop(fc.Source):
    """Reads the orders one at a time; the position is the last order id read."""

    orders = [%(orders)s]

    def read(self, ctx, pos, partition=None):
        later = [each for each in self.orders if pos is None or each > pos]
%(resume)s        for at, each in enumerate(later):
            yield fc.Block([{"order_id": each}], cursor=each, last=at == len(later) - 1)
        if not later:
            yield fc.Block(cursor=pos, last=True)


def test_the_shop_resumes_from_any_position():
    check_source_resumes(Shop(), key="order_id")
'''

_SKIPS_ONE = '''        if pos is not None:
            later = later[1:]
'''


class Outcome:
    """What one pytest run printed and how it ended, and what the flow's test saw."""

    def __init__(self, exit_code, output, timed_out, seen):
        self.exit_code = exit_code
        self.output = output
        self.timed_out = timed_out
        self.seen = seen

    def passed(self):
        return not self.timed_out and self.exit_code == 0

    def __repr__(self):
        return "pytest: exit %s%s\n%s" % (self.exit_code, " (timed out)" if self.timed_out else "", self.output)


class FlowTests:
    def __init__(self, world):
        self.world = world
        self.folder = None
        self.flow = "orders-sync"
        self.destination = "dw"
        self.orders = []
        self.whole = False
        self.delete_cap = None
        self.faults = []
        self.steps = []  # the test's lines before it writes what it saw
        self.result = None
        self.kit = None  # the connector kit's test, when the scenario writes one

    # -- what the developer's test does ---------------------------------------

    def gives_orders(self, flow, orders, destination, whole=False, delete_cap=None):
        self.flow, self.orders, self.destination = flow, list(orders), destination
        self.whole, self.delete_cap = whole, delete_cap

    def refuses(self, order, reason):
        self.faults.append("refuse={%r: %r}" % (str(order), reason))

    def asks_to_try_again(self, times, minutes):
        self.faults.append("retries=%d, retry_after=timedelta(minutes=%d)" % (times, minutes))

    def fails_for_good(self, reason):
        self.faults.append("fail=%r" % reason)

    def has_run(self):
        self.steps.append(_RUN % {"destination": self.destination})

    def changes_total(self, order):
        self.steps.append('    source.put(order(%d, total="15.00", updated_at=2))\n' % order)

    def gone_from_source(self, order):
        self.steps.append("    source.remove(%r)\n" % str(order))

    def runs(self):
        self.has_run()
        return self._pytest(self._flow_test(), flows=True)

    # -- the connector kit ----------------------------------------------------

    def destination_adds_copies(self, destination, adds_copies):
        self.destination = destination
        self.kit = {"write": _ADDS_A_COPY if adds_copies else _UPDATES_BY_KEY}

    def kit_resends(self, check, orders):
        text = _DESTINATION_TEST % {
            "check": check,
            "write": self.kit["write"],
            "destination": self.destination,
            "orders": ", ".join(str(each) for each in orders),
        }
        return self._pytest(text)

    def source_gives(self, orders, skips_one):
        self.kit = {"orders": orders, "resume": _SKIPS_ONE if skips_one else ""}

    def kit_resumes(self):
        text = _SOURCE_TEST % {"orders": ", ".join(str(each) for each in self.kit["orders"]), "resume": self.kit["resume"]}
        return self._pytest(text)

    # -- running pytest -------------------------------------------------------

    def _flow_test(self):
        change = 'fc.Cursor("updated_at")'
        if self.whole:
            change = "fc.Full(delete_cap=%s)" % self.delete_cap if self.delete_cap is not None else "fc.Full()"
        self._write("shop_flows/flows.py", _FLOWS % {"change": change, "flow": self.flow, "destination": self.destination})
        self._write("shop_flows/__init__.py", '"""The shop\'s flows."""\n')
        return _FLOW_TEST % {
            "orders": ", ".join("order(%d)" % each for each in self.orders),
            "cursor": "" if self.whole else ', cursor="updated_at"',
            "destination": self.destination,
            "faults": ", ".join(self.faults),
            "steps": "".join(self.steps),
            "seen": SEEN_FILE,
        }

    def _write(self, name, text):
        if self.folder is None:
            self.folder = Path(tempfile.mkdtemp(prefix="fcon-flow-tests-"))
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _pytest(self, test_text, flows=False):
        self._write("conftest.py", _CONFTEST)
        self._write(TEST_FILE, test_text)
        command = [shutil.which("uv") or "uv", "run", "--project", str(stack.REPO_ROOT), "python", "-m", "pytest",
                   "-q", "-p", "no:cacheprovider", "--rootdir", str(self.folder), TEST_FILE]  # fmt: skip
        env = {key: value for key, value in os.environ.items() if not key.startswith("FCON_")}
        env["PYTHONPATH"] = str(self.folder)
        env["PYTHONIOENCODING"] = "utf-8"
        timed_out = False
        try:
            done = subprocess.run(  # noqa: S603 - our own uv, our own test
                command, cwd=str(self.folder), env=env, capture_output=True, text=True, encoding="utf-8",
                timeout=TIMEOUT_S)  # fmt: skip
            code, output = done.returncode, done.stdout + done.stderr
        except subprocess.TimeoutExpired as expired:
            timed_out, code, output = True, None, (expired.stdout or "") + (expired.stderr or "")
        seen_path = self.folder / SEEN_FILE
        seen = json.loads(seen_path.read_text(encoding="utf-8")) if flows and seen_path.exists() else None
        self.result = Outcome(code, output, timed_out, seen)
        self.world.screen.command("pytest %s" % TEST_FILE, output, code)
        return self.result

    def close(self):
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)

    # -- what came back -------------------------------------------------------

    def _seen(self):
        if not self.result.passed() or self.result.seen is None:
            raise AssertionError("the flow's test did not pass: %r" % self.result)
        return self.result.seen

    def received(self, expected):
        """Why "dw" did not receive exactly those (operation, order) pairs, if it did not."""
        got = [tuple(each) for each in self._seen()["received"]]
        wanted = [(op, str(order)) for op, order in expected]
        return None if got == wanted else "expected %r, got %r" % (wanted, got)

    def holds(self, expected):
        got = [tuple(each) for each in self._seen()["holds"]]
        wanted = [(str(order), op) for order, op in expected]
        return None if got == wanted else "expected the holds %r, got %r" % (wanted, got)

    def set_aside(self, order, reason):
        got = self._seen()["set_aside"]
        return None if [str(order), reason] in got else "expected %r set aside for %r, got %r" % (order, reason, got)

    def attempts_with_one_key(self, order, attempts):
        sends = [each for each in self._seen()["ledger"] if each[1] == str(order)]
        if [each[0] for each in sends] != list(range(1, attempts + 1)):
            return "expected %d attempts of %s, got %r" % (attempts, order, sends)
        return None if len({each[2] for each in sends}) == 1 else "the keys differ: %r" % sends

    def clock_moved(self, minutes):
        seen = self._seen()
        if seen["clock_moved_s"] != minutes * 60:
            return "the clock moved %s s, not %d minutes" % (seen["clock_moved_s"], minutes)
        return None if seen["real_s"] < NO_REAL_WAIT_S else "the runs took %.1f s of real time" % seen["real_s"]

    def delivery_failed(self, reason):
        got = [tuple(each) for each in self._seen()["deliveries"]]
        return None if got == [("failed", reason)] else "expected one failed delivery for %r, got %r" % (reason, got)

    def check_passed(self):
        return None if self.result.passed() else "expected the check to pass: %r" % self.result

    def check_failed_saying(self, words):
        if self.result.passed() or self.result.timed_out:
            return "expected the check to fail: %r" % self.result
        return None if "KitFailure" in self.result.output and words in self.result.output else (
            "expected the check to fail saying %r: %r" % (words, self.result))  # fmt: skip
