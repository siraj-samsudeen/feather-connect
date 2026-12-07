## Why

A worker (#45) runs only **read** tasks today. Once read, a flow's data sits in an open version:
nothing plans a run, seals what was read into a version, or sends it to the routes, unless a
developer does it by hand with `fcon data read` and `fcon data deliver`. This change (issue 82,
engine build f of #42) has a worker claim and run the other three kinds of task, **plan**,
**seal** and **deliver**, the way it runs reads: under the same leases, fencing and kill margin,
with time limits per kind and a package's crashes counted on its task.

What people get: a run queued for a flow goes all the way on its own: planned, read, sealed into
a version, and delivered to each of its routes (R3.1, R3.6, R6.1). A destination's code runs in a
package host, as a source's does, so it never sees the database's address or another package
(R2.17, convention 16). A run's state says how its reading and sealing went, while its deliveries
go on, retried and failed on their own (R6.2, R6.10; #43's answers of 5-Dec-2026). An operator
sees the waiting work of each kind with `fcon workers`.

## What Changes

- **Plan task**: a worker claims it, starts its run, and adds the run's read and seal tasks, in
  one transaction. In this change a run reads a dataset that is not split into slices, whole; a
  run of a sliced dataset fails at planning, saying so (the owner's answer A to question 1 on #82,
  7-Dec-2026; planning slices is #94). An event-fed dataset's run plans no read.
- **Read task**: unchanged, except that its read is kept under the task's id, so its seal task
  finds it, and an attempt cleans up what its own earlier, lost attempt left open.
- **Seal task**: once the run's reads have ended (#43's barrier), a worker seals the done reads
  through #35's sealing, and the task's end commits in the same transaction, fenced by its token.
  The seal makes the routes' deliveries (#36), and each delivery that may go gets its deliver task
  in that same transaction. A seal that cannot be made (an empty slice that may not be empty)
  fails the task, and the run, and cleans the read up.
- **Deliver tasks for every delivery that may go**: a delivery made waiting, or moved back to
  waiting or to reversing (a retry, an approved hold, a release, a reverse), gets an open deliver
  task in the same transaction (#42 round 1 fix 2). One open task per delivery stays the engine's
  unique rule.
- **Deliver task**: a worker claims it, starts its delivery through #36's ledger, and has a
  package host run the route's destination block by block (`find` for blocks maybe sent, then
  `write`, or `reverse`), recording each block's answers. The ledger counts the delivery's tries
  and decides when it fails; the task follows: done when applied, failed when failed, back in
  the queue otherwise. A delivery waiting behind an earlier one, or on a paused route, puts the
  task back without spending a try.
- **The package host** learns a `deliver` frame beside `read`: the block's changes cross as an
  Arrow stream, the destination's outcomes come back the same way.
- **`fcon workers`** lists the waiting work of each kind (plan, read, seal, deliver), and the
  package versions that waiting reads and deliveries need and no live worker hosts.
- **`fcon data deliver`** stays a developer's tool: it sends a route's deliveries in its own
  process, without a worker. A deliver task finding its delivery already applied ends done.

How we will know it is broken: log lines under `fcon.worker` and `fcon.hosting` for each task
that starts and ends, naming tenant, task, run, kind and, for a deliver task, the delivery and
route, never a token, a record or a secret; the run's end under `fcon.engine`. `fcon workers`
shows waiting work piling up per kind. Nothing measured and no alert yet; the alert for a failed
task (R11.2) comes with the alerting work.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `running-work`: a run planned, read, sealed and delivered on workers; a delivery's failure
  stays its own; the waiting work listed per kind.

## Impact

- Code: `fcon_server.worker` (plan, seal and deliver task effects, the supervisor's claim of
  every kind), `fcon_server.hosting.session` (the deliver conversation), `fcon_sdk.boundary`
  (the host's `deliver` frame, changes and outcomes as Arrow), `fcon_server.delivery` (a deliver
  task with every delivery that may go), `fcon_server.data` (a read kept under a given id; sealing
  in the caller's transaction), `fcon-cli`'s `fcon workers`.
- Data: no migration. Deliver tasks use the task table's existing columns and unique rule.
- Tests: inner tests against Postgres with real host processes; acceptance scenarios that queue
  a run and start a real worker.
- Docs: `docs/architecture.md` (the three kinds on workers), `docs/runbook.md` (waiting work per
  kind), `docs/requirements.md` § 7 (convention 18).
- Undoing it: no data change; a worker of the previous version claims only reads, and leaves
  plan, seal and deliver tasks queued.
- Not in this change: planning sliced datasets (#94), the scheduler that queues runs
  (#44), a seal task taking the dataset's newest package version (events, #37), budgets (#46),
  fault tests (#47).
