## Context

The contract is #42 (D-03) with its three review rounds, #43's answers (3-Dec-2026: a day's run
closes once no seal task is open; a run fails only for a failed plan, read or seal task) and
#53's host boundary. Already built: the engine's tasks, claims, leases, endings and the seal
task's barrier (#43); workers, hosts, renewal, the kill margin and the read task (#45, #53);
sealing (#35); the delivery ledger and its services (#36, which built deliveries without tasks
and `fcon data deliver` as a stand-in for this issue).

```mermaid
flowchart LR
    subgraph worker["fcon worker (supervisor, holds the database address)"]
        plan["plan task<br/>start run, add read + seal"]
        seal["seal task<br/>seal done reads, make deliveries"]
        read["read task"]
        deliver["deliver task<br/>start, block done, finish"]
    end
    subgraph host["package host (no database, no FCON_*)"]
        src["source.read"]
        dest["destination.find / write / reverse"]
    end
    pg[("Postgres<br/>run, task, version,<br/>delivery, attempt")]
    plan --> pg
    read <-->|"read / block / ack / end"| src
    read --> pg
    seal --> pg
    deliver <-->|"deliver / outcomes"| dest
    deliver --> pg
```

## Goals / Non-Goals

**Goals:** a worker claims and runs plan, seal and deliver tasks; a run goes from queued to
succeeded or failed without a person; a delivery's state and its task's move in one transaction;
`fcon workers` counts waiting work per kind.

**Non-Goals:** planning sliced datasets (#94, the owner's answer A on #82); the scheduler (#44); events and a
seal task taking the dataset's newest version (#37); budgets (#46); fault tests (#47).

## Decisions

### 1. Plan and seal run in the supervisor; read and deliver in a host

Planning reads only the catalog, and sealing only the store: neither runs package code, so
neither needs a host. Any worker claims a plan or seal task; a read or deliver task only a worker
hosting its package version (#45 decision 5). So a worker hosting no package still plans and
seals, and `fcon workers` names unhosted versions only for waiting reads and deliveries.

- Rejected: plan and seal on hosted versions only. A worker would need a package's code to do
  work that never runs it, and a run would stall behind an unhosted version for no reason.

### 2. A read is kept under its task's id

`start_read` takes the read's id, and the read task gives its own. The seal task then finds what
to seal from the run's tasks (`reads_to_seal`'s done reads) with no new column. Before a read
task starts its read, it cleans up versions still open under its id: they are its own earlier
attempt's, whose lease was lost, and their blocks were fenced by an old token. Without this the
retry would wait for that read's 5-minute lease.

- Rejected: a `read_id` column on the task (a migration for a value the task's id already is).

### 3. The plan adds one read and one seal; sliced datasets wait for question 1

The plan task's effect, in one transaction: start the run (queued → running, #43's `start_run`,
in its own transaction right after the claim), take the flow's dataset at the task's package
version, get its one slice (`{}`, "All"), add a read task and a seal task of that slice, and end
the plan done. A `Full()` dataset's read is complete, a `Cursor()` one reads changes from its
position, an event-fed dataset plans no read (its seals come with events, #37). A dataset split
into slices fails the plan with a lasting error, "planning a dataset split into slices is not
built yet (issue 94)": the run fails, saying so. The owner's answer A to question 1 on #82
(7-Dec-2026); planning slices is #94 (slices from a table in the package, each with its own
connection and schedule, and a route that fans out over the table).

### 4. The seal and its task's end commit together

`sealing.seal_in(tx, ...)` is the seal's statements inside the caller's transaction (today's
`seal` opens one and calls it). The seal task's transaction: lock the run (design decision 5 of
#43), seal each done read of the run in id order, then `finish` the task, fenced by its token:
a lost lease rolls the seal back. The seal makes the deliveries (#36 decision 2), and each one
made waiting gets its deliver task in that transaction (decision 5). `SET LOCAL
statement_timeout` holds the seal to its time limit (10 minutes, a worker setting): a seal over
it is rolled back and tried again later.

A seal that cannot be made (`EmptySliceError`: a complete read found nothing in a slice that may
not be empty) cleans up the run's done reads and fails the task, so the run fails (#43's answer)
and the slice is free for the next run. A database error tries it again; the reads stay open.

- Rejected: sealing in one transaction and finishing the task in another (a crash between them
  leaves a sealed version and a seal task to repeat; the repeat finds nothing open, but the run's
  record of what sealed it is lost).

### 5. Every delivery that may go has an open deliver task, made where it moves

#42 round 1 fix 2: no work without a task. #36's ledger has two places a delivery becomes one a
sender may start: `add_delivery` making it waiting, and `ledger.move` to waiting or reversing
(retry, approved hold, reverse, a restart's or a skip's new deliveries go through these). Both
now add a deliver task (`add_task`, the engine's own work), naming the delivery, its route's
flow and package version. The engine's unique rule (one open task per delivery) makes a second
add a no-op, so a delivery that comes back to waiting while its old task is still queued keeps
that task.

A delivery that leaves waiting for held, skipped, superseded or lost keeps its queued task: when
a worker claims it, the ledger refuses to start the delivery, and the task ends cancelled (or
done, when the delivery was applied meanwhile, as by `fcon data deliver`). That is round 3 fix
2's pairing reached at the claim rather than at the move.

- Rejected: a sweeper job that makes missing deliver tasks. Nothing runs the sweeper until the
  scheduler (#44), and a task made at the move costs one insert.
- Rejected: cancelling the task in every move away from waiting. Five more places to keep in
  step with the task, for a task that ends cancelled at its claim anyway.

### 6. The ledger counts a delivery's tries; the deliver task follows it

A delivery already counts its tries against its route's `tries` setting and decides when it
fails (#36). A second count on the task would disagree with it. So a deliver task ends as its
delivery's attempt ends, in one transaction:

| The ledger says | The task |
|---|---|
| applied (or reversed) | done |
| failed (lasting error, or the route's last try) | failed, with the delivery's reason |
| tried again (a passing error) | back in the queue, spending no task try, after a wait that grows with the delivery's tries |
| waiting behind an earlier delivery, paused, being delivered by another sender | back in the queue, no try spent: after a minute, at the pause's end, after a lease |
| it cannot start (held, skipped, superseded, lost) | cancelled; done if applied or reversed |

Between tries the delivery stays applying, as #36 built it, so its next start ends the cut-short
attempt and finds the blocks maybe sent. Round 3's pair "queued with applying" therefore occurs,
on purpose: the ledger's attempt rows, not the task's state, say whether a block may have been
sent.

A host crash during a deliver task ends the delivery's attempt with a passing error ("its package
crashed") and counts the crash on the task; the third crash fails the task and the delivery
(#45 decision 4). A lost task lease stops the host and writes nothing: the delivery's own lease
runs out and its next start ends the attempt as crashed.

### 7. The host's `deliver` frame: one block, one answer

The supervisor sends `deliver` with the package, contract, modules, the route's name in the
package, the destination's settings and secrets, the block's description (delivery, number,
slice, kind, key, whether to reverse) in the header, and its changes as an Arrow stream: each
change's fields as columns, beside hub columns for its id, operation, key, idempotency key,
known pieces (JSON) and maybe-sent mark (`fcon_sdk.boundary.blocks`). The host finds the route's
destination, resolves its settings, asks `find()` about maybe-sent changes, `write()`s the rest
(or `reverse()`s the block), and answers `outcomes`: an Arrow stream of change id, status,
destination id and reason, checked by the supervisor against the block's change ids. Errors end
it as a read's do: `end` with passing (`Retry`, unclassified) or lasting (`Fail`, code errors).
One frame per block keeps the host between blocks waiting, with nothing of the delivery in it.

- Rejected: the changes' metadata in the header (64 KB caps it below one block of 5,000).
- Rejected: one `deliver` frame per delivery with the host asking for blocks (the host would
  drive the ledger's order; the supervisor must record each block before the next).

### 8. Time limits per kind

A read keeps its hour for the whole task; a deliver task 15 minutes for each block, so a long
delivery that moves on block by block is never cut short; both kill the host (#45 decision 3).
Plan and seal take 10 minutes through `statement_timeout`, since no host runs them. The route's own
`time-limit` still ends a delivery's attempt when its lease is no longer renewed (#36). All four
are worker settings until the operator settings (#34) take them.

### 9. `fcon data deliver` stays a developer's tool

It works a route's deliveries in its own process, without a worker, which a developer trying a
destination still wants. It and a worker never send one delivery at once: the ledger's attempt
lease refuses the second (#36 decision 3). Its help says the deliver task does this on workers.

## Threats

- **Destination code reaching the database or secrets:** it runs only in a host, started with
  #53's empty environment; tested by a destination that reports what it finds.
- **A host lying in its answer:** outcomes are checked against the block's change ids and
  statuses; an unknown id, a missing one or a bad status breaks the protocol, which ends the
  attempt lasting and stops the host. Reasons and destination ids are cut and cleaned of the
  task's secrets before they are stored.
- **A zombie worker sealing or delivering:** the seal's and the deliver task's endings are fenced
  by the task's token in the transaction that writes the effect; a block's answers are fenced by
  the delivery attempt's lease (#36).
- **Secrets in a destination's error:** cleaned with the task's secrets before the ledger stores
  them, as the stand-in does.

## Risks / Trade-offs

- [A delivery behind a slow earlier one retries every minute] → one claim a minute per waiting
  delivery; a wake on the earlier delivery's end is the sweeper's later (#44).
- [Two ways to retry a failed delivery] → `fcon retry <task>` requeues the failed deliver task
  (#57); when a worker claims it and finds its delivery failed, it moves the delivery to waiting
  first (the ledger's retry, fresh tries), so "the failed task is requeued" stays round 2's one
  retry. `fcon data retry <delivery>` moves the delivery, which adds a new task (decision 5).

## Migration Plan

No migration. Undoing it is running the previous version: its workers claim only reads and leave
the other kinds queued; its seals make deliveries without tasks, which this version's moves give
tasks once they move.

## Open Questions

None. Question 1 (sliced datasets) was answered A by the owner, 7-Dec-2026; the rest is #94.
