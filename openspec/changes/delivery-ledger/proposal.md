## Why

Reads are stored as sealed versions (issue 35), but nothing records what each route was sent, so
nothing can be delivered safely: a crash could send a version twice or lose it, an order could
overtake its own delete, and an operator could not see what a destination answered. This change
builds the delivery half of the data model agreed in issue 31 (points 6, 7, 9, 14 and 15, with
review rounds 1 to 3): the ledger, order, holds and cross-references (issue 36). The deliver task
on workers (issue 82) runs on top of it.

What people get: every version reaches every route once, in order, slice by slice; an operator
sees for any delivery its attempts, what was sent for each record and what the destination
answered, counted as applied, already current or refused; a slice that fails stops only itself on
that route; work that needs a person waits as a hold that only an approver decides; a route added
to a live flow first receives the current state, then follows live; and each record's id at the
destination is kept, so an update never creates a second copy.

## What Changes

- **Deliveries**, made in the sealing transaction, one per version and route that is on (paused
  routes included), with the states of issue 31 round 3: waiting, applying, applied, failed,
  held, skipped, superseded, reversing, reversed and lost. A switched-off route gets none.
- **Attempts**: when each ran, its outcome, the error's kind and its message with secrets removed;
  and per record, the exact payload sent and the destination's answer, in compressed blocks split
  by day.
- **Outcomes counted per delivery** (R7.23): applied, already current, refused, set aside, waiting
  for approval or a parent, and replaced.
- **Block progress and idempotency keys**: each block sent carries its delivery and number as its
  key, the same on every retry; a block is marked done once, only after the destination's answer,
  in the transaction that keeps the answer and the cross-references, so a resumed delivery skips
  it.
- **Order per route and slice**: a delivery waits until the ones before it are done, and says
  which it waits behind. **Superseding** a failed delivery by a newer version that holds
  everything, by an operator or automatically when the route's setting says so. **Skipping**, with
  a reason. **Replay**: a new delivery of a kept version, refused naming the newer one when a newer
  version is waiting, applying or applied on that route. **Reversing** an applied delivery.
- **New routes' starting versions**: a route added to a live flow, or switched on again, starts
  each slice from its current state, then follows live; it says when it restarted.
- **Set-aside records and holds**, kept apart: a set-aside record has a reason and is retried,
  dismissed or replaced; a hold waits for an approver's decision, for a whole delivery or for the
  records that need approval, while the rest go on.
- **Cross-references**: the id each destination gave each record, per route, kept while the
  dataset exists, looked up and corrected by an operator.
- **Parent before child**: a child record waits until its parent has reached the parent's route,
  then goes; after the route's limit it is set aside as "parent missing".
- **The approver right on API tokens**, and **`fcon holds`** on the API: list, approve and reject,
  with a reason (moved here from issue 57).
- **A developer's stand-in for delivering**, `fcon data deliver` and its sibling commands, while
  the deliver task waits for issue 82 (subject to the owner's answer on issue 36).
- ADRs 0033 and 0034.

## Capabilities

### New Capabilities

- `deliveries`: each version reaches each route once and in order, with what was sent and what
  the destination answered; failures, skips, superseding, replays and reversals; new routes'
  starting point; set-aside records, holds, cross-references and parent before child.

### Modified Capabilities

- `server-commands`: an API token can carry the right to decide holds, and `fcon holds` lists,
  approves and rejects them.

## How we will know it is broken

- **Logs** (with the tenant and the request or job id, never a record's content or key): each
  delivery made, started, applied, failed (with the error's kind), skipped, superseded, replayed,
  reversed or lost, with its route, slice and version; each hold decided, by whom; each
  cross-reference corrected, by whom; each child set aside as "parent missing".
- **Measures:** the counts per delivery are the measure (applied, already current, refused, set
  aside, waiting); an attempt's duration is in its log line.
- **Alerts:** none yet. The dashboard's alerts (a route failing, a child waiting past its limit, a
  hold waiting) come with the dashboard (issues 86 and 87); the runbook gets an entry for a route
  stuck behind a failed delivery.

## Impact

- Code: `fcon_server.delivery` (new: the ledger, order, attempts, holds, set-aside records,
  cross-references, parents, starting points), `fcon_server.data.sealing` (deliveries made in the
  seal), `fcon_server.catalog` (a new route or one switched on again gets its starting point),
  `fcon_server.users.tokens` and the API (the approver right, holds), `fcon_cli` (`fcon holds`,
  the `fcon data` stand-in commands).
- Database: one expand-only migration: nine new tables, the delivery's foreign key on tasks, and
  the token's approver column; the upgrade also makes the answers' days ahead.
- Docs: `adr/0033`, `adr/0034`, `docs/architecture.md` (the ledger), `docs/runbook.md`,
  `docs/requirements.md` § 7 (convention 18).
- Not in this change: the deliver task on workers and real destinations from packages (issue 82),
  the `fcon query` views of deliveries and cross-references (issue 83), retention's expiry and the
  inbox (issue 37), the dashboard's ledger pages (issues 86 and 87), shape-change holds (R3.14,
  subject to the owner's answer on issue 36).
