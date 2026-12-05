# ADR Review Manifest

- Status: completed
- Review date: 2026-12-05

## Review Summary

No new repository-level ADR. A first version proposed one for its own host protocol; once #53's
host boundary was merged (ADR 0031, pyarrow in the flow library), the workers build on that
boundary and the proposal was dropped (design decision 1). None superseded.

## In-Force ADRs Reviewed

- 0005 psycopg, sync, plain SQL: in force; the supervisor uses a thread per task, not asyncio
  (design decision 3).
- 0006 Settings from environment variables: in force; `FCON_WORKER_TASKS` is one more.
- 0009 A tenant on every row and call: in force; the worker's heartbeat row carries the tenant it
  starts in (design decision 6).
- 0013 Short transactions: in force; each block, renewal and heartbeat is its own transaction,
  and no transaction stays open while the host works.
- 0028 Our own engine on Postgres: in force; the supervisor is its caller.
- 0029 The database's clock for expiries: in force; heartbeats use it.
- 0030 Engine exceptions to tenant scope and audit: in force; the claim stays the one
  cross-tenant read, now filtered by the worker's hosted versions, and the supervisor's moves
  write no audit record.

## Decisions Not Recorded As ADRs

- One thread per task, crashes counted on the task, the heartbeat table, fenced read blocks
  (design decisions 3 to 7): inside the engine's agreed design, recorded in `design.md`.
