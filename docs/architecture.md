# Architecture

The whole system on one page, for a developer new to it. Any change that adds or removes a
service, a store or an outside system updates this page (`change-modes` § Definition of Done).
The diagrams follow the `c4-diagrams` skill. The reasons for each choice are in [`adr/`](../adr/).

## Context: who and what it talks to

```mermaid
flowchart LR
  dev["Developer: writes flows in Python"] --> fc["Feather Connect"]
  op["Operator: runs, monitors and repairs flows"] --> fc
  agent["AI agent: the same, through the same rights"] --> fc
  fc --> src["Sources: the systems flows read from"]
  fc --> dst["Destinations: the systems flows deliver to"]
```

Sources and destinations arrive with the first connectors; each has a fake and a contract test
(#28).

## Containers: what runs, and where data lives

```mermaid
flowchart LR
  browser["Browser"] --> proxy["Caddy: https and certificates (production)"]
  proxy --> server["fcon server: FastAPI and Jinja2 under Uvicorn"]
  cli["fcon command line: users, db upgrade and status, the catalog and settings, data"] --> db
  server --> db[("Postgres 18: schema fcon")]
  migrate["fcon db upgrade: one-shot, before the server starts"] --> db
  worker["fcon worker: claims tasks, runs each in a package host"] --> db
  worker --> host["package hosts: one package version's code each, no database"]
```

| Container | What it does | Talks to |
|---|---|---|
| `fcon server` | The dashboard: signed-in pages rendered on the server, `/healthz` and `/readyz` | Postgres |
| `fcon` command line | Adding and managing users, upgrading the database, recording the catalog, operator settings, starting the server; for a developer, reading a file into a dataset and following its records (`fcon data`); and the project commands, offline (`fcon new`, `check`, `run`, `test`, `build`; `docs/project-commands.md`) | Postgres; the project commands reach no database, they run the flow library, pytest and `uv build` |
| `fcon db upgrade` | Applies the database's waiting upgrades, under a lock, before the server starts | Postgres |
| Postgres 18 | Every table in the schema `fcon`, each keyed by tenant | — |
| Caddy | In production only: https with automatic certificates, in front of the server | `fcon server` |
| `fcon worker` | Claims the read tasks of the package versions it hosts and runs each in a package host; renews leases, kills hosts that hang or crash, writes the blocks read and ends the attempts; a heartbeat every 10 s | Postgres; its package hosts over pipes |
| Package host | A child process of the worker running one package version's code: reads a source block by block and answers in JSON lines; sees no database address or secret | Sources (destinations come with the deliver effect) |

One container image, `fcon`, runs every role; the command decides which (`docs/deploy.md`).

## Stored data

A read of a dataset's slice (a *partition*) is kept as a *version* of it, open until it is
sealed in one transaction (ADRs 0020 to 0024). Everything lives in Postgres:

```mermaid
flowchart LR
  read["A read: records in blocks"] -->|each block, with its read cursor| block[("record_block: zstd Parquet, split by day")]
  read -->|open version = the read lock| version[("version")]
  seal["Sealing: one transaction"] -->|only what changed| state[("record_state: one row per dataset and key")]
  seal -->|number, counts| version
  seal -->|commit number, last| progress[("dataset_progress")]
  snapshot["The snapshot, as of commit N"] --> base[("snapshot_base and snapshot_block")]
  snapshot --> block
```

- **Partitions** hold a slice's typed values, its start and end in UTC, and its business name's
  labels. **Versions** hold kind, state, counts, read cursor and position; their records are in
  **record blocks**, one zstd Parquet file per block, in a table with one partition per day so old
  days are dropped whole (made 90 days ahead by `fcon db upgrade`).
- **Record state** is one row per dataset and key: fingerprint, current slice, last-changed
  version, present or removed. Sealing compares each read with it and writes only what changed.
- **Commit numbers** rise per dataset, given last in sealing, so "as of N" is exact. The
  **snapshot** of a partition is a base as of N plus the later versions; compaction swaps a new
  base in whole.
- The code is `fcon_server.data`, above the store. The rules it shares with the flow library's
  in-memory engine (fingerprints, a record's slice, its key) are the shared core's, `fcon_sdk.core`
  (ADR 0025).

## The engine: runs and tasks

Every piece of work (planning a run, reading a partition, sealing it, delivering a version) is a
task in Postgres, claimed with a lease, so a worker that dies loses nothing (ADR 0028). Three
tables, written only by `fcon_server.engine`:

- **`fcon.run`**: one per start of a flow (a schedule's time, a day, a readiness firing, a run by
  hand, a backfill), each kept once by its own unique key. Queued, running, then succeeded,
  failed or cancelled; or skipped with its reason. A day's run is created running and closes
  after its day ends in the flow's time zone.
- **`fcon.task`**: the four kinds (plan, read, seal, deliver) in one table. Queued with a "not
  before", claimed with a token and a lease, waiting with its reason, or done, failed or
  cancelled. Unique indexes keep one open task per delivery and one open seal task per partition.
  A seal task is claimable only once every read of its run has ended.
- **`fcon.task_attempt`**: one row per claim that ends with an outcome, appended only.

A claim picks the next task across tenants, fairly between flows, with `FOR UPDATE SKIP LOCKED`;
every later write runs in the claimed task's tenant and is fenced by the claim's token, in the
caller's transaction, so a task's effect and its end commit together. Leases and every expiry
are the database's clock (ADR 0029). The engine's own moves write no audit record; an operator's
cancel or retry does (ADR 0030). A run ends in the transaction that ends its last plan, read or
seal task, its row locked first. The sweeper reclaims expired leases (failing a task at three
claims with no recorded end), catches missed wakes and closes ended days. The scheduler (#44)
will run it.

## Workers and package hosts

A worker (`fcon worker --package <folder>`, ADR 0031) claims the read tasks of the package
versions it hosts, up to its tasks at once (`FCON_WORKER_TASKS`), and runs each on a thread of
its own:

```mermaid
flowchart LR
  supervisor["Supervisor: claims, renews leases, kills, ends attempts"] -->|"read / stop, as JSON lines"| host["Package host: python -m fcon_server.worker.host"]
  host -->|"block, done, error, log"| supervisor
  supervisor -->|"each block, fenced by the claim's token"| db[("Postgres")]
  beat["Heartbeat: every 10 s"] -->|"fcon.worker: hosts and their states"| db
```

- **Hosts.** Package code runs only in a host: a child process started with an environment
  built from nothing (no `FCON_*` setting, no database address), the package's `src` folder on
  its path, in a process group of its own. A worker keeps a **pool** of hosts per package
  version, at most its tasks at once: a host serves one task at a time, so a crash is always one
  task's, then waits idle for the next task of its version, so that task doesn't pay seconds to
  start one. A host that crashed or was killed is never reused; idle hosts stop with the worker.
- **What goes wrong.** A host that hangs is killed at the read's time limit
  (`FCON_WORKER_READ_TIME_LIMIT`), the read tried again; one that crashes is counted on the task,
  failed at three crashes. A host whose package can't be loaded exits with code 3: its version
  is shown as failing and not claimed for a pause that doubles at each failure (5 s up to 5 min).
  A lease not renewed for 20 s gives the task up, its host killed, nothing more written.
- **Seen at work.** `fcon workers` lists the workers, each host's state (starting, running,
  failing), those silent for 30 s as gone, and the package versions waiting reads need that no
  worker hosts. A clean stop lets the running reads end, then sets `stopped_at`. The code is
  `fcon_server.worker`; its lines are logged under `fcon.worker`, naming tenant, worker, task,
  run and package version, never a claim token.

## Code: the three packages

| Package | Holds | Never |
|---|---|---|
| `fcon-sdk` | The library flows are written with: declarations, connector base classes, settings and secrets, reading a package's declarations and writing its catalog file; `fcon_sdk.core`, the pure rules the server and the in-memory engine both run (ADR 0025); `fcon_sdk.engine`, the in-memory engine that runs a flow in one process; and `fcon_sdk.testing`, the test kit and the contract scenarios every engine passes (ADR 0026) | imports the server or the command line |
| `fcon-server` | The web app, the store (database access), users and sessions, the catalog and operator settings, stored data, the engine; imports the flow library's core | is imported by flow code |
| `fcon-cli` | The `fcon` command | holds business rules of its own |

## Data: the catalog and operator settings

Each package version's flows, datasets and routes are recorded as data at install (the catalog,
ADR 0019): one stable entry per full name, such as `shop-flows.orders`, whose id never changes,
a rename only when the code names the old name, and each package version's own copy of every
definition. Later tables (versions, deliveries) point to the stable entry and to the package
version that made them. Beside the catalog, an operator's value per entry and setting; the value
in force is the operator's, else the code's, else the product's default
(`fcon_server.catalog`). Until packages can be installed, `fcon catalog record <file>` records a
package version from a file of its definitions, the file the flow library writes from the code
(`fcon_sdk.write_catalog`), with each connector's settings described as JSON Schema.
