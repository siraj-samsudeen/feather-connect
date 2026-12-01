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
  worker["fcon worker (planned): runs the flows"] -.-> db
```

| Container | What it does | Talks to |
|---|---|---|
| `fcon server` | The dashboard: signed-in pages rendered on the server, `/healthz` and `/readyz` | Postgres |
| `fcon` command line | Adding and managing users, upgrading the database, recording the catalog, operator settings, starting the server; for a developer, reading a file into a dataset and following its records (`fcon data`); and the project commands, offline (`fcon new`, `check`, `run`, `test`, `build`; `docs/project-commands.md`) | Postgres; the project commands reach no database, they run the flow library, pytest and `uv build` |
| `fcon db upgrade` | Applies the database's waiting upgrades, under a lock, before the server starts | Postgres |
| Postgres 18 | Every table in the schema `fcon`, each keyed by tenant | — |
| Caddy | In production only: https with automatic certificates, in front of the server | `fcon server` |
| `fcon worker` (planned) | Runs flows: reads from sources, delivers to destinations | Postgres, sources, destinations |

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

## Code: the three packages

| Package | Holds | Never |
|---|---|---|
| `fcon-sdk` | The library flows are written with: declarations, connector base classes, settings and secrets, reading a package's declarations and writing its catalog file; `fcon_sdk.core`, the pure rules the server and the in-memory engine both run (ADR 0025); `fcon_sdk.engine`, the in-memory engine that runs a flow in one process; and `fcon_sdk.testing`, the test kit and the contract scenarios every engine passes (ADR 0026) | imports the server or the command line |
| `fcon-server` | The web app, the store (database access), users and sessions, the catalog and operator settings; imports the flow library's core | is imported by flow code |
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
