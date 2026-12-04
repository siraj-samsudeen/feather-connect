## Why

The engine's core (#43, merged in #72) stores runs and tasks, but nothing runs them: no process
claims a task, keeps its lease, runs a package's code or ends the attempt. This change builds the
workers that do (issue 45, engine build c of the design agreed in #42): a supervisor per worker
process, and one package host process per package version, which runs only the package's code
and never sees the database (#42 point 6; round 1 fix 1; round 3).

What people get: capacity grows by starting another worker (R15.11); an operator sees which
workers are connected, the code each runs and when each was last heard from (R7.14); a package
that hangs or crashes is stopped without touching any other package (R6.13); a package's code
never reaches the database, the server's secrets or another package (R2.17, convention 16); a
run finishes on the code it started on, while another version runs beside it (R2.19); and a
worker asked to stop finishes its current task first.

## What Changes

- **`fcon worker`**: starts a worker process, its supervisor and its package hosts. It is told
  which package directories to host (`--package <dir>`, repeatable); each is hosted as the
  package version the catalog recorded for it, and a directory whose checksum differs from the
  recorded one is refused. Until area 2 (D-06) builds and installs a package's environment, a
  host runs a plain local package with the worker's libraries.
- **The supervisor** claims only tasks naming a package version it hosts, at most as many at once
  as the operator allows (tasks per worker), and does all the database work: it calls
  `start_run` after claiming a plan task, renews each lease every 10 s, honours a cancel flag at
  the next renewal (at a block boundary), stops a task over its kind's time limit, and ends each
  attempt (done, retry, waiting, failed) with its attempt record.
- **Fencing and the kill margin**: a host is killed 20 s after its task's last good renewal
  (lease minus 10 s), by a steady clock, before any other worker can claim the task; a renewal
  failing once is retried until then, so a database blip doesn't kill every host.
- **The package host**: one process per package version, started on demand, talking to its
  supervisor over its standard input and output. It is handed the work and hands results back;
  it has no database address, no `FCON_*` settings and no secrets in its environment. Two
  versions of one package run side by side; a version stays hosted while any unfinished task
  names it.
- **Crashes**: a host that dies counts a crash against the task it was running, and only that
  one; the third fails the task with a lasting error (#43's comment, item 2). A host that keeps
  failing to start is restarted after a growing pause and shown as failing, while the version
  before it keeps serving (R2.18).
- **The read task's effect**: the host runs the dataset's reading (the source in blocks, the
  dataset transforms and the shape check, as the flow library's engine does); the supervisor
  writes each block through the stored data's reading, checking the task's token on each write,
  and records the read's counts on the task (the owner's addition on #43, 29-Nov-2026). The plan and seal
  tasks' effects wait for a change to sealing's interface (#43's comment, item 4), and the
  deliver task's for the ledger (#36).
- **Heartbeats**: each worker writes a heartbeat every 10 s (its id, its code version, the
  package versions its hosts run and their state); silent for three beats it is shown as gone,
  and its tasks return when their leases expire (#43's sweeper).
- **`fcon workers`**: lists each worker with its code version, the versions it hosts and when it
  was last heard from, and every package version some queued task names that no live worker
  hosts: "no worker hosts version X". The dashboard's workers page comes later and reads the same
  service.
- **Stopping cleanly**: on a stop signal a worker claims no more, finishes its current tasks,
  lets their leases go, stops its hosts and writes its last heartbeat (R15.11).
- **Production**: a `worker` service in `deploy/compose.yaml`, from the one `fcon` image.

How we will know it is broken: log lines under `fcon.worker` (worker started and stopped; a host
started, crashed, restarted or killed, with why; a task claimed, ended, timed out or cancelled;
a lease lost), each naming the tenant, worker, task, run and package version, never a task token
or a secret. A host's own output is passed on as log lines naming the host. Nothing measured and
no alert yet: "a worker gone" and "a version no worker hosts" are shown by `fcon workers` and
later the workers page; the alert for a failed task (R11.2) comes with the alerting work.

## Capabilities

### New Capabilities

- `running-work`: starting workers, seeing them and the package versions they host, stopping a
  worker cleanly, a dataset read running on a worker, a package's code kept apart from the
  database and from other packages, and a hung or crashing package stopped alone. Engine-core
  (#43) left this capability to the first piece a person can watch, which is this one.

### Modified Capabilities

- `deployment`: production runs a worker beside the server, from the same image (an added
  requirement).

## Impact

- Code: a worker package in `fcon-server` (the supervisor, the heartbeat, the host's side of the
  pipe as a small module the host process runs), two commands in `fcon-cli`, and one migration
  that only adds the heartbeat table (convention 15).
- Tests: inner tests against a real Postgres (convention 8), with real host processes for the
  kill margin, crashes, time limits and cancel flags; acceptance scenarios that start real
  workers.
- Dependencies: none new.
- Docs: `docs/architecture.md` (workers and hosts), `docs/deploy.md` and `docs/runbook.md` (a
  worker gone, a version no worker hosts), `AGENTS.md` § Project if a convention needs a check.
- Undoing it: the migration only adds a table; a deployment without the worker service runs as
  before.
- Not in this change: the scheduler (#44), budgets (#46), fault tests (#47), the seal and deliver
  effects (the sealing-interface change, #36), building package environments (D-06), the plan
  task's effect (which partitions to read), the workers page (the dashboard).
