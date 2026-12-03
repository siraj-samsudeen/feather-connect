## Context

Issue 42 is the engine's agreed design: points 1 to 8, amended by three review rounds (later rounds
win), with round 3's state machines, its task-and-delivery pairs and its ownership table as the
contract. This change (issue 43) builds the core every other engine build stands on: the tables,
claiming, leases, ending attempts, runs, the seal task's barrier and the sweeper's first jobs.

The store (`fcon_server.store`) already gives transactions scoped to one tenant, the who-and-when
columns, the row version and the audit record (ADRs 0009 to 0014). Nothing in the product runs the
engine yet: the scheduler (#44) and the workers (#45) will.

```mermaid
flowchart LR
    subgraph server["fcon-server process"]
        leader["Scheduler leader (#44)<br/>runs the sweeper"]
        supervisor["Supervisor (#45)<br/>claims, renews, finishes"]
        sealing["Sealing (#35)<br/>effect of a seal task"]
        ledger["Ledger (#36)<br/>deliveries"]
        engine["Engine (this change)<br/>fcon_server.engine"]
        store["Store<br/>fcon_server.store"]
    end
    pg[("Postgres<br/>fcon.run, fcon.task,<br/>fcon.task_attempt")]
    leader -->|sweep| engine
    supervisor -->|claim, renew, finish, wait, fail| engine
    sealing -->|"finish in the same transaction"| engine
    ledger -->|"create deliver tasks, wake successors"| engine
    engine -->|"plain SQL in the caller's transaction"| store
    store --> pg
```

## Goals / Non-Goals

**Goals:**

- The unique indexes and the claim count first (#42 round 3): one open task per delivery, one open
  seal task per partition, the run keys, the poll keys.
- Claiming with leases by the database's clock, a token per claim fencing every write, fair
  claiming with a cap per flow.
- The task and run state machines of #42 round 3, each move a function, each refusing a move the
  table doesn't list.
- Runs finishing in their last task's transaction; the day's run and its close; the seal task's
  barrier.
- The sweeper's jobs that need only these tables, each safe to repeat.

**Non-Goals:**

- A spec capability: nothing a person can watch runs the engine yet (proposal). OpenSpec's status
  shows specs unchecked until the archive, which uses `--skip-specs`.
- The scheduler and leader term (#44); the supervisor, hosts, enforcing time limits and honouring
  cancel flags at a block boundary (#45); budgets (#46); fault tests (#47).
- The delivery side of the task-and-delivery pairs (#36): the engine gives the task moves and
  takes the caller's transaction, so #36 moves both in one.
- The operator settings (#34): the caller hands the engine its numbers (proposal).

## Decisions

### 1. The engine's operations take the caller's transaction

Each operation (`claim`, `renew`, `finish`, `retry`, `wait`, `wake`, `fail`, `cancel`, the
sweeper's jobs) takes an open store `Transaction`. A task's effect and its "done" mark commit
together (#42 point 2): the supervisor opens one transaction, runs the effect (sealing, marking a
block delivered) and calls `finish`; `finish` checks the claim's token and raises when it is no
longer current, so the effect rolls back with it. Callers keep these transactions short and never
call another system inside one (ADR 0013). Nothing outside `fcon_server.engine` writes the engine's
tables.

Rejected: the engine opening its own transactions. Effect and mark become two commits, and a crash
between them repeats the effect or loses the mark.

### 2. Claiming and the sweeper's scans are the only cross-tenant reads

The store gets one narrow way to run a statement across tenants that accepts only the engine's
claim and the sweeper's scans (expired leases, missed wakes, day runs to close); any other
statement through it is refused, and a test shows it. A claim returns the task with its tenant;
every later statement (renew, finish, the effect) runs in a transaction whose context is built
from that tenant, so convention 11 holds: the tenant comes from the job. Fair claiming works over
(tenant, flow).

Rejected: a worker looping over tenants. Listing the tenants is itself a cross-tenant read, every
idle tenant costs a query per round, and fairness across tenants becomes a second loop.

### 3. Only people's actions write audit records

The engine's own moves (claim, renew, finish, retry, wait, wake, reclaim, close) are fenced plain
SQL in the engine's store module, with no audit record. They still set `updated_at`, `updated_by`
(`system:engine`) and the row version, so an operator's edit read at an older version is refused
(convention 13). A renewal is the exception: it moves only the lease's end, since an operator
would otherwise nearly always find a running task changed by someone else (changed 02-Dec-2026,
review round 1). Their record is the task's attempts (decision 4), its states and times, and the
log lines. An operator's cancel or retry goes through the store's helpers with its audit record.
The engine's own creation of work (scheduled runs, poll tasks, a plan's reads and seal task,
deliver tasks) is unaudited too, through a store insert that fills the who-and-when columns and
writes no audit record; a run a person or an agent starts by hand is audited.

Rejected: auditing every move (a lease renewal every 10 s per running task fills the audit log
with records no one reads); auditing all but renewals (two to four records per task, repeating the
attempts).

### 4. One task table for every kind; attempts in their own table

- `fcon.run`: the flow, how it started (schedule, hand, readiness, backfill, day), its state and
  skip reason, its start key columns, the day and time zone of a day's run. Unique partial indexes
  per kind of start: (tenant, flow, scheduled time) for scheduled runs; (tenant, flow, day) for a
  day's run; their own keys for readiness firings and runs by hand.
- `fcon.task`: kind and state (text with a `CHECK`), the run, the flow, the package version, "not
  before", priority, tries spent, the claim count, the current token, the lease's end, the waiting
  reason and the task it waits for, the cancel flag, and typed, nullable reference columns
  (`partition_id`, `delivery_id`, the poll's interval time) with a `CHECK` per kind on which are
  set. Unique partial indexes: (tenant, delivery) over queued, claimed and waiting; (tenant,
  partition) for seal tasks over queued and waiting; (tenant, flow, interval time) for poll tasks.
- `fcon.task_attempt`: append-only, one row per claim that ends with an outcome: the token, the
  attempt number, the outcome, the error's class (passing or lasting) and message, when it started
  and ended. A lost lease writes no attempt and spends no try (#42 round 3).

References to flows, partitions and deliveries carry the tenant and are indexed. The catalog (#34)
and the stored data (#35) merged while this change was planned, so a second migration gives the
flow references a foreign key to the catalog's entries and the partition reference one to the
partitions; the delivery reference waits for #36 (changed 01-Dec-2026, after merging main).

Rejected: a table per kind (claiming and fairness split over four queries, each operation four
times); references in a JSON column (no later foreign key; the unique indexes become expression
indexes over JSON).

### 5. A run's row is locked before any of its plan, read or seal tasks ends

Every transaction that makes a run's plan, read or seal task terminal, or changes the run (cancel,
close, start), first locks the run row, then changes the task and checks the others. Two last
tasks ending together then serialize, and exactly one finishes the run and wakes a run queued
behind it. Locks go run before task, so cancel (run, then its tasks) and finish (run, then the
task) can't deadlock. Deliver tasks don't take it: deliveries don't hold a run open (#42 round 1
fix 3). The sweeper's missed-wake job is a backstop, not the mechanism. As built, a run goes
queued to running in `start_run`, which the supervisor (#45) calls right after claiming a plan
task, in a transaction of that task's tenant: starting it inside the claim would lock the task
before the run, and the claim's transaction is not the task's tenant (decision 2). A worker dying
between the two leaves the run queued until the plan task is claimed again (changed
02-Dec-2026).

Rejected: checking without the lock (two last tasks each see the other open, and the run never
finishes); a counter of open tasks on the run (the same lock, plus a number that can drift);
serializable isolation (retries on the hottest path, against ADR 0013).

### 6. Fair claiming picks each flow's head, then locks one with SKIP LOCKED

One statement: among (tenant, flow)s under their cap, take each one's oldest claimable task
(queued, "not before" passed, its predecessor done); order those by priority, then age; lock the
first free one with `FOR UPDATE SKIP LOCKED LIMIT 1`, and set it claimed with a new token, claim
count plus one and the lease's end. Two workers racing for one head: one locks it, the other takes
the next flow's. As built, the ranking goes past the head: every claimable task of a flow is
ranked by priority then age, offset by the flow's claimed tasks, and those past the cap are left
out; so when a head is locked, or one flow is alone, the claim takes that flow's next task rather
than nothing, and the heads still go first. The cap is soft: concurrent claims can pass it by the number of workers claiming
at that instant. The claim's index covers queued tasks across tenants (priority, "not before"),
the one index not led by the tenant (convention 14), recorded with decision 2's exception.

Rejected: a strict cap with an advisory lock per flow (every claim in a busy flow waits on one
lock); one queue in arrival order (a backfill delays every other flow, #42 point 8).

### 7. The database's clock is `statement_timestamp()`

Leases, "not before", retry waits and the day's close are set and compared with
`statement_timestamp()`, never the application's clock (#42 round 1; ADR 0029). It is fixed for
one statement, so a claim compares every row against one time and can use the claim's index,
which `clock_timestamp()` (a new value per row) can't; unlike `now()`, it doesn't stay at the
transaction's start. The day of a day's run is computed from the flow's time zone by the
application's clock (#42 round 1: local time is the application's).

Rejected: `now()` (a lease set late in a transaction starts in the past); `clock_timestamp()` (no
index use, and rows compared against different times in one statement).

### Supporting choices

- **Tokens** come from `new_id()`, one per claim; the claim count is raised at each claim and
  cleared when an attempt ends with a recorded outcome (#42 round 3 fix 4), or when the task
  waits: a wait is a recorded end of the claim too, so budget waits (#46) never add up to the
  three claims that fail a task (changed 02-Dec-2026).
- **Retry waits** roughly double from the first wait, randomised by up to half of it, capped at
  the longest wait; a "retry after" from the other system is honoured up to its cap.
- **Settings** are one frozen value per call (tries, first and longest wait, the "retry after"
  cap, the lease and its renewal, the cap per flow), with #42's defaults from one function.
- **Logs** under `fcon.engine`: one line per sweeper action and per finished run, naming the
  tenant, run, task and kind, never a token.

## Threats

Tenant isolation and fencing are the security-relevant parts (`security-baseline`):

- **A tenant's worker reaching another tenant's rows** (a bug, or a crafted task): only the claim
  and the sweeper's scans read across tenants, through a method that refuses any other statement;
  every write after a claim is scoped to the claimed task's tenant. Tested: any other statement
  through the cross-tenant method is refused; a task of tenant A can't be finished in tenant B's
  context.
- **A zombie worker writing after losing its lease** (a long pause, a slow network): every
  "effect plus done" and every renewal checks the token; a stale one raises and rolls the effect
  back. Tested with two connections: a reclaim, then the old claim's `finish`.
- **A task that kills its worker every time** (exhausting workers): the claim count fails it at
  three claims with no recorded outcome. Tested.
- **A task token in a log line or error message:** never written; tested on the sweeper's log.

## Risks / Trade-offs

- [Cross-tenant reads and an audit exception] → Narrow, tested, and recorded in an ADR for the
  owner to decide; the code review checks that only `fcon_server.engine` writes these tables.
- [A run's endings serialize on its row] → Each transaction is a few milliseconds; deliver tasks,
  the busiest kind, don't take it.
- [The cap per flow is soft] → Passed by at most the workers claiming at one instant; budgets
  (#46) are the exact limit that protects other systems.
- [The delivery reference has no foreign key until #36] → Only the engine's tests write it before
  then; #36 owes the key, named on its issue.

## Migration Plan

Three migrations that only add: the three tables and their indexes; the foreign keys to the
catalog's entries and the partitions; and a partial index per sweeper scan (claimed tasks, tasks
waiting for a predecessor, running day's runs), each led by the tenant, so the claim's index stays
the one that isn't (convention 15; changed 02-Dec-2026, review round 1). Nothing calls
them on a live server until #44 and #45, so undoing this change is leaving them unused. The two
roles of ADR 0014 apply as for every table: the app role reads and writes them.

## Open Questions

- The owner, on the PR: no spec capability in this change, against the issue's "Touches" line
  (proposal).
- The owner, at the ADR step: decisions 2, 3 and 6's exceptions to conventions 11 and 14 recorded
  together in one ADR (0030), beside 0028 (the engine) and 0029 (the database's clock).
- Answered by the owner on #43, 3-Dec-2026 (all four suggestions accepted):
  1. A run whose plan, read and seal tasks have all ended, some cancelled and none failed,
     succeeds if at least one is done; the run page (#53 onwards) shows the cancelled ones. As
     built, one whose tasks were all cancelled ends cancelled, rather than staying running.
  2. An operator's retry by hand starts the task's tries again (`tries_spent` back to 0).
  3. A day's run closes after its day once no seal task is open (a failed one has ended); it is
     marked failed only for a failed plan, read or seal task, never for a failed deliver task. A
     failed seal task can still be retried by hand while the run is open, before its day ends.
  4. An operator never cancels a day's run; switching the flow off ends its stream instead.
- Settled by the developer, 01-Dec-2026: the engine's own creation of runs and tasks writes no
  audit record (decision 3, ADR 0030); a run started by hand is audited.
