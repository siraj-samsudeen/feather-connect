## Why

Every piece of work the product does (planning a run, reading a partition, sealing a version,
delivering it) needs a durable place to live, so that killing a process loses nothing (R6.1) and
costs a task at most one retry (Q-05). The ledger (#36) and events (#37) can't be built without
it, and the scheduler, workers, budgets and fault tests (#44 to #47) build on it. Issue 42 settled
the design and D-03: our own engine, on Postgres, behind a small interface. This change builds its
core (issue 43).

What people get, once the scheduler and the workers run it: work a worker took is never lost when
that worker dies, and it is picked up again when its lease runs out; a failing step is retried
with growing, randomised waits and then fails visibly, never silently (R6.2, R6.4); a busy or
broken flow can't starve the others (R6.13); and every run ends in a recorded state.

## What Changes

- **Tasks.** One table for the four kinds (plan, read, seal, deliver), with the states and moves
  of #42 round 3: queued (with "not before"), claimed, waiting (with its reason), done, failed,
  cancelled. Each task records its run, its package version, its tries, its claim count, its
  current token and a cancel flag, and the id of what it works on.
- **The unique indexes first** (#42 round 3): one open task per delivery; one open seal task per
  partition; the run keys (flow and scheduled time; flow and day for a day's run; their own keys
  for readiness and hand-started runs); poll tasks keyed by flow and interval time.
- **Claiming.** `FOR UPDATE SKIP LOCKED`, a lease by the database's clock (30 s by default),
  renewal, and a new token per claim that every "effect plus done" transaction checks, so a
  worker that lost its lease can't write. Fair claiming: the oldest claimable task of each flow
  in turn, a cap per flow, high priority first; a task that waits never holds a slot.
- **Ending an attempt.** Done; retry (back to queued with a growing, randomised "not before");
  waiting with its reason, spending no try; failed (last try, a lasting error, three host crashes
  it caused). Cancelling: at once for queued and waiting tasks, by the flag for a claimed one. An
  operator's retry requeues a failed deliver task, or a failed seal task of a day's run still
  open. Waking moves a waiting task to queued, in the transaction that satisfies its condition.
- **Order.** A task can wait for another task (its predecessor) and is woken when that one is
  done; #36 uses this for the strict order of deliveries.
- **Runs.** The states of #42 round 3. A run goes queued to running at its first plan claim, and
  finishes in the transaction that makes its last plan, read or seal task terminal; a failed run
  is final. A run queued behind another (overlap) has its plan task waiting, woken when the
  earlier run finishes. A day's run is created running and closes after its day ends in the
  flow's time zone and no seal task is open, failed only if a plan, read or seal task failed;
  an operator never cancels it (the owner's answers 3 and 4 on #43, 3-Dec-2026).
- **The seal task's barrier.** It becomes claimable when every read of its run is terminal; it
  seals the done ones through the sealing interface #35 provides, and allows deletes only if no
  read failed.
- **The sweeper,** every job safe to repeat: reclaims expired leases (claim count kept; at three
  claims with no recorded outcome the task fails), catches a missed wake (of a successor task or
  a queued run), and closes day runs whose day has ended. Its jobs that need other builds' tables
  (recreating missing tasks for deliveries and events, read locks, open versions, connection
  hours) come with those builds.
- **Settings passed in.** The numbers #42 makes operator settings (time limits per task kind,
  tries and waits, the "retry after" cap, the cap per flow) are handed to the engine by its
  caller, with #42's defaults (6 tries over about 30 minutes, a 30 s lease renewed every 10 s)
  until the operator settings (#34) supply them. Time limits and cancel flags are stored on the
  task; the supervisor (#45) enforces them.
- **References by id.** Flows (#34), partitions (#35) and deliveries (#36) don't exist yet: the
  engine refers to them by id, with the tenant, indexed, and with no foreign key; each of those
  builds adds its own in its migration.
- **ADRs 0028** (the engine: our own, on Postgres; settles D-03) **and 0029** (the database's
  clock for leases and every expiry, the recorded exception to convention 12).

How we will know it is broken: one log line per sweeper action (a lease reclaimed, a task failed
after three claims, a missed wake caught, a day's run closed) and per run that finishes, naming
the tenant, run, task and kind, never a task token. Nothing measured and no alert yet: nothing
runs the engine on a live server until the scheduler (#44) and the workers (#45). The alert for a
task that failed after its last try (R11.2) comes with the alerting work, with its runbook entry.

## Capabilities

### New Capabilities

None in this change. Nothing a person can watch runs the engine yet, so its behaviour is pinned
by inner tests only (as the storage foundation did for tenant scoping and row versions). The
`running-work` spec, with its scenarios, comes with the first piece a person can watch: the
workers (#45) or the run page. This differs from the issue's "Touches" line; the owner is asked
on the PR.

### Modified Capabilities

None.

## Impact

- Code: a new engine package in `fcon-server` (the store layer's plain SQL, convention 7), and
  one migration that only adds tables and indexes.
- Tests: inner tests against a real Postgres, marked as needing the database (convention 8),
  including races between two connections (two claims of one task, a reclaim during a late
  write).
- Dependencies: none new.
- Docs: `adr/0028`, `adr/0029`; `docs/requirements.md` (D-03 settled); `docs/architecture.md`
  (the engine); `AGENTS.md` Â§ Project, convention 12 pointing at its exception.
- Undoing it: the change only adds tables, and nothing calls them on a live server yet.
- Not in this change: the scheduler and its leader (#44); workers, the supervisor and package
  hosts, and enforcing time limits (#45); call budgets (#46, which only uses a task's waiting);
  fault tests (#47); sealing itself (#35); deliveries and their paired states (#36); events
  (#37); the operator settings (#34).
