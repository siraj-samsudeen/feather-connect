## Context

Issue 49 (rounds 1–6, later rounds win) agreed the SDK; this change is its build 2: the in-memory
engine and the test kit, with the contract scenarios first. Build 1 (issue 50) put the contract's
types and the shared core (`fcon_sdk.core`, ADR 0025) in the flow library. The engine runs the
steps the ownership table gives the supervisor and the host ("the same steps in memory"): read,
dataset transform, shape check, fingerprint, route to slices, compare, seal; route `write`, keys,
marks, cross-references and outcomes. It has no budgets, leases, workers or fencing (round 3).
Route transforms, lookups and SQL are build 6; the host boundary and Arrow blocks build 4.

```mermaid
flowchart LR
  test["a flow's test<br/>(pytest fixtures)"] --> run["MemoryEngine.run(flow)"]
  subgraph engine["fcon_sdk.engine (one process)"]
    run --> read["read in blocks<br/>from the position"]
    read --> tr["dataset transforms,<br/>shape check"]
    tr --> cmp["fingerprint, slice,<br/>compare with record state"]
    cmp --> seal["seal a version per slice;<br/>move the position"]
    seal --> deliver["deliver each version per route,<br/>in order: keys, find(), write,<br/>outcomes, retries"]
    state[("in-memory store:<br/>record state, snapshot, versions,<br/>deliveries, ledger, cross-references")]
    cmp -.-> state
    seal -.-> state
    deliver -.-> state
  end
  core["fcon_sdk.core<br/>(shared with the server)"]
  tr --> core
  cmp --> core
  deliver --> core
  run --> result["RunResult: counts, received,<br/>set_aside, holds, ledger"]
  contract["fcon_sdk.testing.contract<br/>(scenarios over any engine)"] --> run
  contract -. "issue 54" .-> pg["the Postgres engine"]
```

## Goals / Non-Goals

**Goals:** run a flow once in one process with state kept between runs; the run's result
(`received`, `set_aside`, `holds`, `ledger`, counts, delivery states); memory sources and
destinations, a recording destination, a controlled clock, injected faults, pytest fixtures; the
connector kit's three checks; the contract scenarios, reusable against another engine.

**Non-Goals:** `fcon run` and `fcon test` (issue 52, which calls this engine); budgets, leases,
connection hours, cancel flags (the server's engine); route transforms, `ctx.lookup`, SQL (build
6); Arrow tables and the host boundary (build 4); approving holds and an operator's retry (build
7); a new route's starting version from the snapshot.

## Decisions

### 1. The engine is `fcon_sdk.engine`; the kit is `fcon_sdk.testing`, its fixtures turned on by the project

The engine is library code `fcon run` (issue 52) will call, so it is not under `testing`. The kit
holds the memory connectors, the controlled clock, the faults, the connector kit, the contract
scenarios and a pytest plugin, `fcon_sdk.testing.plugin`, with the fixtures `fcon_clock` and
`fcon_engine`. A project turns the plugin on with one line in its `conftest.py`
(`pytest_plugins = ["fcon_sdk.testing.plugin"]`), which `fcon new` (issue 52) writes. Only the
plugin imports pytest, so pytest is an optional extra, `fcon-sdk[testing]` (ADR 0026).

- Rejected: a `pytest11` entry point that pytest loads by itself — it would load in every pytest
  run of an environment that has the flow library, the server's own tests included, and it is
  imported before coverage starts, so its own lines would never count.
- Rejected: pytest as a dependency of the flow library — every package host would carry it.

### 2. A test replaces a flow's connectors by name, for one run

The developer's flow declares its real source and destinations at import (`PostgresTable`, a
CRM); the test must not edit that code. `engine.run(flow, sources={"orders": MemorySource(...)},
destinations={"dw": MemoryDestination("dw")})` runs the flow with those connectors in place of
the dataset's source and the routes' destinations, by dataset and route name; a name the flow
does not have is refused. The engine keeps its store between runs, so the test passes the same
memory connectors again for a second run.

- Rejected: flows written with memory connectors and swapped by an environment switch — a switch
  in the code (point 1: "anything beyond is a function, not a switch"), and the real flow would
  go untested.
- Rejected: patching the module's objects (`monkeypatch`) — the flow's routes hold their
  destinations, so a patch misses them, and every test repeats it.

### 3. The contract scenarios are Python functions over an engine, not Gherkin

`fcon_sdk.testing.contract` holds one function per scenario, each taking a factory that makes an
engine with a given clock, and raising `ContractBroken` with what differed. `CONTRACT_SCENARIOS`
lists them for `pytest.mark.parametrize`. The flow library's own tests run them against the
in-memory engine; issue 54 runs the same list against an adapter of the Postgres engine that has
the same `run` and result. They cover: new records sent, only changes sent again, a source's
delete and a full comparison's delete, a record moving between slices, versions in order behind a
failed one, the same idempotency keys on a retry, a refused record set aside, an invalid record
set aside before sealing, too many deletes held, a missing outcome as a retry, a programming
error failing the delivery at once, `find()` after a crash, a `Retry` after a partial write, and
a read resumed after a crash. Budgets, leases and a piece that disappears (route transforms,
build 6) are left to the Postgres engine and build 6.

- Rejected: Gherkin in the spec as the contract — the acceptance suite starts the product as its
  own process and never imports its code, while issue 54 needs the scenarios inside the server's
  tests over a database; and the contract speaks of keys, attempts and slices, not product words.

### 4. Waits are on the run's clock, doubling from one minute, six tries, no randomness

Issue 42 point 4: passing errors are retried with waits that roughly double, randomised, six
tries by default, honouring a "retry after" up to a cap. The engine waits by moving its clock
(the controlled clock in a test, so no real time passes) by 1, 2, 4, 8 and 16 minutes, or by
`Retry(after=...)` capped at an hour; the sixth failed try fails the delivery. The waits are not
randomised, so a test sees the same waits every time. The tries, first wait and cap are the
engine's arguments.

- Rejected: real sleeps — breaks a test that takes seconds; randomised waits — a test of the waits
  is not repeatable, and randomness spreads load across workers, which one process doesn't have.

### 5. A crash is `Killed`, raised inside a connector

A host crash (out of memory, a signal) cannot be simulated in one process by killing it, so the
kit's faults raise `Killed`, a `BaseException` a connector's own `except Exception` cannot
swallow. The engine treats it as a crash: the attempt has no outcome and spends no try (issue 42),
the next attempt marks its changes `maybe_sent`, and three crashes fail the delivery. Raised by a
source, the read stops with its blocks and read cursor kept, and the next run resumes it.

- Rejected: running connectors in a subprocess and killing it — slow, and R1.4 asks for one process.

### 6. The store mirrors the data model, for one tenant, on the engine object

The engine's store keeps what issue 31 keeps, as plain Python data: a position per dataset and
the open read's blocks and cursor; record state per key (fingerprint, slice, present or removed,
last version); the snapshot of each key's latest record; versions per slice with their sealed
blocks and counts; deliveries per route and version with their state; the ledger of every
attempt per change; set-aside records; holds; and the cross-references (route, key, and the
destination id of each piece). It belongs to one tenant, the engine's (`"local"` by default),
which every version, delivery and ledger entry carries, so the contract scenarios can compare it
with the Postgres engine's. A new engine is an empty store.

- Rejected: comparing with the previous run's records — issue 31 rejected it (can't see moves or
  deletes, breaks when a version expires).

### 7. Where an error lands

- A dataset transform that raises, returns several records or changes the key sets that record
  aside with the reason (issue 31 point 9, "transform error"); the rest go on.
- An exception from the source's `read` (other than `Killed`) fails the run's read: nothing is
  sealed, the position stays; the blocks read so far and their cursor are kept, and the next run
  resumes the read from that cursor. A shape check with `on_invalid="fail_version"` fails the read
  and keeps nothing.
- An empty complete read of a dataset that has records fails, unless it allows an empty slice
  (issue 31, R3.9).
- In a delivery: `Retry` and an unclassified exception are passing; `Fail` and a programming error
  (`TypeError`, `KeyError`, `AttributeError`, `NameError`) fail the delivery at once, the latter
  with its traceback; a change missing from `Outcomes` is a `Retry`; a `refused` outcome sets the
  record aside on that route.
- A failed delivery stays failed; later versions of its slice wait behind it on that route (the
  core's `may_start`); other slices and routes go on.

## Risks / Trade-offs

- [The in-memory engine and the Postgres engine drift] → the shared core holds the rules, and the
  contract scenarios run against both (issue 54); a difference fails the build.
- [This PR is larger than the soft limit of about 600 lines] → the engine, the kit and the
  contract come together because the contract is written first and needs the engine to pass;
  the code is split into one file per step (read, seal, deliver) so each reads on its own.
- [The in-memory store grows with every run] → it lives only as long as a test or one `fcon run`.

Nothing to undo: the change adds library code only; no stored data, no server code.
