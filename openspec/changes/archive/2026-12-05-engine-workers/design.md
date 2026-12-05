## Context

Issue 42 is the engine's agreed design; round 3's ownership table gives this build two
components: the **supervisor** (claims, renews, fences, kills hosts, applies time limits,
honours cancel flags, counts crashes, writes attempts) and the **package host** (runs only
package code, sees no database). Engine-core (#43, merged in #72) gives the operations they
call, each taking the caller's transaction: `claim`, `renew`, `finish`, `retry`, `wait`, `fail`,
`finish_cancelled`, `start_run`. Stored data (#35) gives reading: `start_read` and
`Read.add_block`, each block in its own short transaction.

The owner chose (4-Dec-2026, in the session): the host runs the read task's effect only;
`fcon worker --package <dir>` starts a worker for named package folders; `fcon workers` lists
workers and the versions no worker hosts.

```mermaid
flowchart LR
    operator(["Operator"])
    subgraph worker["fcon worker process"]
        supervisor["Supervisor<br/>claims, renews, kills, ends attempts"]
        beat["Heartbeat<br/>every 10 s"]
    end
    subgraph hosts["Host processes, per tenant and package version"]
        h1["orders 1.0"]
        h2["orders 2.0"]
    end
    pg[("Postgres<br/>fcon.task, fcon.worker,<br/>fcon.version blocks")]
    operator -->|"fcon worker / fcon workers"| worker
    supervisor <-->|"JSON lines on stdin / stdout"| h1
    supervisor <-->|"JSON lines on stdin / stdout"| h2
    supervisor -->|"engine + reading, fenced by the token"| pg
    beat --> pg
```

## Goals / Non-Goals

**Goals:** the supervisor's jobs from round 3's table; one host per package version, started on
demand and kept while an unfinished task names it; the read task's effect; heartbeats and the
listing; claiming only hosted versions; stopping cleanly.

**Non-Goals:** the plan, seal and deliver effects (a worker claims only read tasks until their
builds add the others; the supervisor's `start_run` call comes with the plan effect); building package environments and OS-level
sandboxing (D-06); the scheduler (#44), budgets (#46), fault tests (#47); the workers page.

## Decisions

### 1. The host and its protocol are #53's

The host boundary was built by #53 (OpenSpec change `host-boundary`, merged in PR #77; ADR 0031,
pyarrow in the flow library): `fcon_server.hosting.process.start_host` starts
`python -m fcon_sdk.boundary` with the package's source folder (`src/` in a project's layout) on
its import path, in an empty folder of its own; `fcon_server.hosting.session.run_read` hands it a
read task, checks each block again, writes it through `Read.add_block` fenced by the task's
token, and returns a `ReadEnding`. This build turns that ending into the engine's moves
(`worker/reads.py`) and keeps no protocol of its own. A first version of this PR had its own
JSON-lines protocol (a proposed ADR 0031 of the same number); it was replaced by #53's when
`main` was merged in, and that ADR dropped.

Not handled here, from #53's notes: lookups (`ctx.lookup`) are refused with a lasting error until
build 6 pins them; settings values and secrets are an environment's (area 2), so a task is handed
none; the shape is checked by the host, not again by the supervisor, until the catalog's
definition gives the shape in the form `DatasetChecks` takes.

### 2. A host starts with an environment built from nothing

#53's `host_environment`: an allow-list of what the operating system needs to start Python, and
`PYTHONPATH` naming the package's folder. No `FCON_*` setting, no database address, no secret
key. Checking a package's code against the catalog (`worker/code.py`) imports it in a process
started the same way.

### 3. One thread per running task; the kill margin on a steady clock

`fcon worker` runs the supervisor's loop in its main thread: claim while under the worker's
"tasks at once" (an operator setting, `FCON_WORKER_TASKS`, default 4), and start a thread per
claimed task. The task's thread talks to its host, writes each block, and renews the lease
every 10 s in its own short transaction, keeping the time of the last good renewal by
`time.monotonic()`. A renewal that fails is retried at the next tick; once the last good one is
20 s old (lease minus 10 s, #42 round 3) the thread kills the host and gives the task up without
writing anything (the sweeper returns it). Over the kind's time limit the thread kills the host
and ends the attempt as a retry, with a passing error "over its time limit"; a read still moving
its cursor doesn't spend a try (#42 round 1 level 2). A renewal that returns the cancel flag
ends the task as cancelled after the current block. psycopg stays synchronous (convention 7).

A package version's hosts are a pool of single-task hosts. A host serves one task at a time (so
a crash is always one task's) and **never serves two tenants** (#53's rule: a host keeps every
secret it was handed to mask its output, and a tenant's secret must not reach another's task):
the pool keeps hosts by tenant and version. When the task ends, its host goes back to the idle
hosts of its tenant and version, and the next task of that version takes a warm host
rather than paying seconds to start one (#42 point 6). A worker has at most its "tasks at once"
hosts; an idle host of another tenant or version is stopped to make room. A host that crashed, was killed
or broke the protocol is never reused. Idle hosts stop with the worker.

Rejected: asyncio (the store and engine are synchronous; two styles in one process); a process
per task (#42 point 6 rejects it); one host running several tasks at once (the protocol would
need a task id on every line, and a crash could not be laid on one task).

### 4. Host crashes are counted on the task row

A migration adds `host_crash_count` to `fcon.task` (default 0, only added, convention 15). When
a host dies while running a task, the transaction that ends the attempt raises it; under three
it ends the attempt as a retry with a passing error "its package crashed"; at three it fails the
task with a lasting error "its package crashed three times" (#42 point 8). An operator's retry
clears it, as it clears the tries (#43's answer 2). The crash is counted against that task only;
other tasks on the same host, if any, end as retries without a crash.

Rejected: counting attempt rows by their message (a message is text for people, not a count);
a fourth error class (changes the attempt table's `CHECK`, which convention 15 forbids editing).

### 5. The claim takes the worker's hosted versions

`claim` gets the list of (package, version) pairs the worker hosts and keeps only tasks whose
flow's package and `package_version` are in it, through the flow's catalog entry. Only read
tasks are claimable by a worker in this build (Non-Goals). A version the worker could start but
isn't running yet counts as hosted: hosts start on demand.

"No worker hosts version X" is computed by the listing: package versions named by a queued read
task that no live worker's heartbeat lists.

Rejected: claiming any task and handing back those not hosted (every worker churns through
every other worker's tasks, each a claim and a release).

### 6. A worker's heartbeat is its own row

A new table `fcon.worker`, keyed by tenant and id like every table (convention 14), in the
tenant the worker starts in (`request_tenant()`, `default` until M2): its code version, its
hosts (package and version) as JSON, when it started, when
it was last heard from (the database's clock, ADR 0029), and when it stopped. Written every 10 s
by its own thread; a clean stop sets `stopped_at`, and the listing leaves stopped workers out.
Silent for three beats (30 s) is shown as gone. Rows of workers stopped or gone for a week are
removed by the next worker's start, so the table stays small.

Rejected: a heartbeat column on the tasks (an idle worker would be invisible); Postgres's own
session list (shows connections, not code or package versions).

### 7. Each block the read writes is fenced by the task's token

`Read.add_block` gets an optional fence, called inside its block's transaction: the supervisor's
fence renews the task's lease with its token, so a block from a worker that lost its claim rolls
back with `LeaseLostError` (#42 round 2: fencing covers every write). The read's counts (records
read; unchanged and candidates as reading sorts them) go on the task in `finish`'s transaction,
in nullable columns the same migration adds; added, changed and deleted are the seal's and come
with its effect. A read task names its partition (a slice of a dataset; the whole dataset is its
one partition), from which the supervisor finds the dataset and its slice values.

Rejected: the task's token checked only at `finish` (a zombie's blocks would land in an open
version another worker is writing).

### 8. A worker may host no package (the owner, 5-Dec-2026, on #45)

`fcon worker` with no `--package` starts a worker that sends heartbeats and claims nothing.
Production then shows a live worker, and `fcon workers` lists every version that waiting work
needs and no worker hosts. Once D-06 installs packages, the same worker starts hosting them. So
`deploy/compose.yaml` runs a `worker` service beside the server, from the same image, with no
package.

Rejected: dropping the deployment requirement until D-06 (the owner chose the live worker).

## Threats

Package code is outside input to the supervisor (`security-baseline`):

- **A package reaching the database or secrets:** decision 2; tested by a host that reports its
  environment. Residual: the host runs as the same operating-system user, so it can read files
  that user can, such as a `.env` file; installed packages in their own environments (D-06)
  close this, and `docs/deploy.md` says not to leave the secret key in a readable file.
- **A package attacking the supervisor through the pipe:** #53's frames and checks (decision 1).
- **One tenant's secret reaching another's task:** a host never serves two tenants (decision 3).
  Tested.
- **A hung or flooding package:** killed at the kill margin or time limit; standard error is read
  line by line with a length cap. Tested with real host processes.
- **A zombie worker writing:** decision 7, plus engine-core's fenced `finish`. Tested with two
  connections.
- **A task token in a log line:** never written (engine-core's rule); the host never gets it.

## Risks / Trade-offs

- [The host shares the worker's libraries until D-06] → One package's dependency clash shows as
  its host failing to start, shown as failing (R2.18), not as a crash of others.
- [Threads and kills on Windows] → Kills use `Popen.kill()` on the host, which has no children of
  its own; the inner tests run on Windows in CI (non-blocking until M1).
- [A worker's tenant until M2] → The claim still reads across tenants; the heartbeat's tenant is
  only the one it started in. M2 revisits, with the catalog check.

## Migration Plan

One migration that only adds: `fcon.worker` with its index on `last_heard_at` led by the tenant,
and the task's `host_crash_count` and read-count columns. Undoing it is leaving the worker
service out of `deploy/compose.yaml`; nothing else calls these.

## Open Questions

- The owner, on the PR: the 4 tasks at once per worker and the time limits per kind (read 1 h,
  plan and seal 10 min, deliver 15 min) are defaults #42 doesn't give; operator settings (#34)
  replace them later.
