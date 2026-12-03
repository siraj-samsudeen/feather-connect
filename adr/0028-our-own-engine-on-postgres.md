# 0028. Durable execution: our own engine, on Postgres, behind a small interface

- Status: accepted
- Date: 2026-12-01
- Decision-makers: the project owner (accepted 3-Dec-2026)
- Decided in: issue #42, point 3 (catalogue decision D-03); built in issue #43

## Context and Problem Statement

R6.1 asks that killing any process loses no acknowledged work, and Q-05 that a restart costs a
running task at most one retry. Runs, their tasks, retries, waits, time limits, scheduling among
several servers and call budgets all need somewhere durable to live. D-03 asked whether that is an
existing durable-execution engine behind a small interface of our own, or our own.

## Considered Options

- Our own engine on Postgres: a run table and a task table are the state; workers claim tasks with
  `FOR UPDATE SKIP LOCKED` and a lease; a wait is a task whose "not before" lies ahead; a run
  finishes when its tasks do.
- A Postgres-based workflow library.
- A separate engine server.

## Decision Outcome

Chosen option: "our own engine on Postgres", because the run, task and delivery rows are then the
only record of the work, and every rule of ADR 0013 (row versions, `SKIP LOCKED` with leases,
unique constraints) applies to it unchanged. A task's effect and its "done" mark commit in one
transaction, in the caller's transaction, and every claim carries a token that each write checks,
so a worker that lost its lease cannot write. The engine lives in `fcon_server.engine`; nothing
outside it writes its tables. Its interface (claim, renew, finish, retry, wait, wake, fail,
cancel, sweep) is small enough to put another engine behind later.

### Consequences

- Good, because there is one source of truth for runs and tasks, and no second system to run,
  back up or keep in step with the database.
- Good, because effects inside the database are exactly-once by their transaction, without
  idempotency keys.
- Bad, because we build and own what a library would give: leases, retries, waits and runs
  finishing (about one build issue more), proven by the fault tests of Q-04 (#47).
- Rejected: a workflow library, which keeps its own workflow state beside ours (two sources of
  truth), shapes our model and brings its upgrades and internals to debug; a separate engine
  server, against R15.2 and Q-07 and heavy for one machine (Q-15).
