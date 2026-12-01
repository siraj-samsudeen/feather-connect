## Why

A developer can now declare a flow in Python (issue 50), but cannot run it: nothing reads its
source, finds what changed or delivers it, except the server's engine, which needs Postgres, a
worker and a package host. R1.4 promises a flow runs once on the developer's own machine, in one
process, against in-memory systems; R1.6 promises a test kit that loads source records, runs the
flow and checks what each destination received, the ledger and the holds. A team writing its own
connector also needs to prove it survives a crash halfway through a write.

This change builds that engine and that kit (issue 51, build 2 of the SDK design agreed in issue
49, rounds 1–6, with issue 31's amendments). It runs the same steps as the server's engine and
the same shared rules (`fcon_sdk.core`), and it brings the contract scenarios both engines must
pass, so the laptop and the server can never disagree about what a flow does.

What people get: a flow's tests run in a second, with no server or database; they see what each
destination received, what was set aside and why, what waits for a person, and every attempt in
the ledger; a second run shows only what changed; faults (a refusal, a retry, a crash mid-write)
are one line of a test; a connector's author proves it is safe to resend with three ready-made
checks.

## What Changes

- **The in-memory engine** (`fcon_sdk.engine`): runs a flow once, in one process: reads its
  source in blocks from the dataset's position, runs the dataset transforms and the shape check,
  fingerprints each record against the stored state (added, changed, unchanged, deleted, moved
  between slices), seals a version per slice, and delivers each version to every route in order,
  with idempotency keys, outcomes per change, cross-references, retries with growing waits on
  the run's clock, `Fail`, crashes and `find()` for a search-first destination. State is kept
  between runs, so a second run sends only what changed. No budgets, leases or workers.
- **The run's result:** counts, and per route what was received, what was set aside, the holds
  and the ledger; why a read failed; each delivery's state.
- **The test kit** (`fcon_sdk.testing`): memory sources and destinations, a recording
  destination, a controlled clock, injected faults (refuse a record, raise `Retry` n times, write
  part and then `Retry`, crash mid-write, `Fail`), and pytest fixtures a project's `conftest.py`
  turns on.
- **The connector kit:** three checks a connector's own tests call: a destination killed
  mid-write and resumed leaves no duplicate; a destination that raises `Retry` after a partial
  write leaves no duplicate; a source resumes from any position it gave without losing a record.
- **The shared contract scenarios**, written first: one suite of scenarios, each taking an
  engine, that the in-memory engine passes here and the Postgres engine will pass in issue 54.
- ADR 0026: the test kit is part of the flow library, with pytest as an optional extra.

## Capabilities

### New Capabilities

- `flow-testing`: running a flow in a test with no server: what each destination received, only
  the changes on a second run, refused and invalid records set aside, deletes held for approval,
  retries and their keys in the ledger, and the connector kit's checks.

### Modified Capabilities

None. The flow library's declarations, settings and shape check keep their promises.

## How we will know it is broken

Nothing to watch in production: the engine runs only inside a developer's process (a test, and
`fcon run` from issue 52); it logs through the connector's `ctx.log` and nothing else. In CI, the
contract scenarios and the acceptance scenarios fail the build when the engine's behaviour drifts;
from issue 54 the same contract scenarios run against the Postgres engine.

## Impact

- Code: `fcon_sdk.engine` (new), `fcon_sdk.testing` (new). The shared core is used as it is.
- Dependencies: `fcon-sdk[testing]` adds pytest as an optional extra (ADR 0026); the engine
  itself needs nothing new. The flow library still imports neither the server nor the command
  line.
- Docs: `adr/0026`, the SDK's README (testing a flow), `docs/architecture.md` (the in-memory
  engine beside the server's).
- Not in this change: `fcon run` and `fcon test` (issue 52); the host boundary and Arrow blocks
  (build 4); the contract scenarios against Postgres (issue 54); route transforms, lookups and
  SQL (build 6); budgets, leases and connection hours (the server's engine only); approving a
  hold and an operator's retry of a failed delivery (the server commands, build 7).
