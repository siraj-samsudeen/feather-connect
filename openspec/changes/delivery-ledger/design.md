## Context

Reads are stored as sealed versions of slices, with record state, commit numbers and the
current-state snapshot (issue 35, `fcon_server.data`). The engine has runs and tasks, and a
deliver task's row already names its delivery, with no foreign key yet (issue 43). This change
builds the delivery half of issue 31's data model (build c, issue 36): points 6, 7, 9, 14 and
15, with review rounds 1 to 3 (later rounds win) and round 3's state machines, which list every
allowed move. The deliver task on workers, which runs a package's destination through a package
host, is issue 82's: this change gives it the ledger and the services it calls, each taking the
caller's transaction, as the engine's task moves do, so a delivery's move and its task's move
commit together.

ADRs `adr/0033` (the ledger) and `adr/0034` (a route's starting point) carry the reasons for the
decisions that are hard to undo.

```mermaid
flowchart LR
    read["fcon data read<br/>(stand-in for the read task)"] --> seal["sealing<br/>fcon_server.data"]
    seal -- "same transaction" --> ledger["the ledger<br/>fcon_server.delivery"]
    catalog["catalog recording<br/>and route settings"] -- "a new or re-enabled route" --> starts["route starts<br/>from the snapshot"]
    starts --> ledger
    deliver["fcon data deliver<br/>(stand-in for #82's deliver task)"] -- "start, block done, fail, finish" --> ledger
    deliver -- "write, find, reverse" --> dest["the route's destination<br/>(package code)"]
    holds["fcon holds<br/>(API, approver token)"] --> ledger
    ops["fcon data skip, supersede,<br/>replay, reverse, xref, set-aside"] --> ledger
```

## Decisions

### 1. A delivery per route, slice and commit, sending changes or the slice's state

A delivery is a row of `fcon.delivery`: its route, its dataset and slice, the commit number it
stands at (its version's, or the commit a state is read as of), and what it sends: `changes`
(its version's blocks, one to one) or `state` (the slice's every present record as of its
commit, read from the snapshot, in blocks of the route's batch size). Its *kind* says why it
exists: `live` (made by a seal), `starting` (a route's first, decision 6), `catch_up` (after a
failed delivery is skipped, round 1 fix 1), `moved_out` (a replace-whole-slices route's old
slice after a record left it, round 1 fix 5), `replay`, `released` (records released from a hold
or by their parent, decision 8). A route that replaces whole slices always gets `state`. A
superseding version's delivery is switched to `state`, so the route gets everything the failed
one held, never only the newer changes (round 1 fix 1).

- Rejected: starting versions as `fcon.version` rows of kind `starting`. A version is the
  source's, numbered in its slice and seen by every route; a route's starting point is that
  route's alone, and the snapshot as of N already holds it without copying a record.
- Rejected: one "last applied" mark per route and slice (issue 31 rejects it: no history).

### 2. Deliveries are made in the seal's transaction, after the commit number

`seal` calls `add_deliveries` last, inside its transaction, after `_commit` has locked the
dataset's progress row: one `live` delivery per stored version for every route of the dataset
whose current definition is in the code and that is on (a paused route included, round 2 fix
3), each with `ON CONFLICT DO NOTHING` on (route, version). The routes are read after that lock,
so a route being added (decision 6, which takes the same lock after the sealing locks) is either
seen by this seal or starts from a commit that includes it. A version whose records moved from
other slices also gets a `moved_out` `state` delivery of each old slice, for the routes that
replace whole slices. Under the route's `approval` setting `always`, each delivery is made
`held` with its hold.

- Rejected: a job that makes deliveries after sealing (a crash in between loses a version for a
  route; round 1 fix 3).

### 3. Order: per route and slice, by commit number, one writer at a time

A delivery may start when every earlier one of its route and slice (a lower commit number, or
the same commit made earlier) is done for ordering: applied, skipped, superseded, reversed or
lost (`fcon_sdk.core.order`). `start` takes a transaction lock on the route and slice
(`pg_advisory_xact_lock`, a class of its own), reads the earlier deliveries, and either moves
the delivery to `applying` or answers *waiting behind* the first not done; another delivery of
that route and slice already applying also makes it wait, so one writer works on a route's slice
whatever the engine does. A paused route answers *paused until*.

- Rejected: relying on the engine's one open task per delivery (one per delivery, not per slice).

### 4. Attempts, blocks and answers: marked done once, with what was sent

- `fcon.delivery_attempt` (rows change): inserted `running` by `start`, before anything is sent,
  with the block size the delivery keeps from its first attempt; ended `succeeded`, `retried`,
  `failed` or `crashed`, with the error's kind (`passing` or `lasting`) and its message cleaned of
  secrets by the caller (R10.10). A `running` attempt found by the next `start` was cut short by
  a crash: it is ended `crashed`, and its first block not done is *maybe sent*
  (`fcon_sdk.core.sending`).
- `fcon.delivery_block` (rows only added): one per delivery and block number, inserted with
  `ON CONFLICT DO NOTHING` by `block_done`, in the transaction that also writes the block's
  answers, its cross-references, the delivery's counts and any set-aside or waiting records.
  A block is done only after the destination answered for every change (R6.3, HC-09). Its
  idempotency key is `fcon_sdk.core.keys.block_key(delivery, block)`, the same on every retry of
  that delivery; a replay is a new delivery with its own.
- `fcon.delivery_answer` (rows only added, bulk, ADR 0022): one zstd Parquet block per attempt and
  block, in a table split by day like record blocks (ADR 0023), whose days the upgrade makes ahead
  beside theirs: per change its `change_id`, key, operation, the exact payload sent, the outcome
  (applied, already current, refused, skipped or unanswered), the destination's id and reason.
- The delivery's counts (applied, already current, refused, set aside, waiting for approval,
  waiting for a parent, replaced) are added to in `block_done` (R7.23).

- Rejected: a "blocks done" counter on the delivery (a racing retry can lose an update, and it
  cannot say which block); a row per record for answers (too large at Q-02's volumes; issue 31).

### 5. The moves of round 3's state machine, and nothing else

`fcon_server.delivery.ledger.move` checks every move against round 3's table and writes it
through `tx.update` at the row version read (convention 13: a racing move gets "changed by
someone else"). The operator's moves: retry (failed → waiting), skip with a reason (waiting or
failed → skipped; a failed one also gets a `catch_up` `state` delivery at its commit, so the
route still receives the slice as it was), supersede (failed → superseded, only by a later
delivery of the same route and slice that holds everything: a complete version, or one already
sending `state`; a changes-only version is refused, naming why), replay (a new delivery of a
kept version, refused naming the newer delivery when one of that route and slice is waiting,
applying or applied, and refused when the version is lost or expired), reverse with a reason
(applied → reversing; the deliver side ends it reversed). A seal supersedes a failed delivery
automatically when the route's `supersede-automatically` setting is on and the new version
holds everything. A version marked lost marks its deliveries lost.

### 6. A route's starting point: the snapshot as of the dataset's last commit

`start_route` (as amended: see the summary at the end) takes the dataset's progress row lock,
then the route-and-slice locks, reads the last commit N, adds a `starting` `state` delivery as of N for each slice that has
a sealed version, pins N in the snapshot until those deliveries are done, and records a
`fcon.route_start` row (rows only added: the route, N, `added` or `restarted`, when). It runs
when the catalog records a route new to its dataset, and when an operator switches a route on
again (the setting `on` going from off to on), in that same transaction. While a route is off,
seals make it no deliveries (round 2 fix 4).

- Rejected: keeping deliveries while off and sending them all when switched on (round 2 fix 4).

### 7. Holds, kept apart from set-aside records

- `fcon.hold` (rows change): kind `delivery` or `records` (and `shape_change`, reserved for R3.14, which issue 37 builds: owner, 6-Dec-2026),
  its route, dataset and delivery, its state (waiting → approved, rejected or withdrawn; deciding a
  withdrawn hold is refused), who decided, when and why. Only a caller with the approver grant decides (R6.7, decision 9). Approving a delivery
  hold moves the delivery held → waiting; rejecting moves it held → skipped with the reason.
  Approving a records hold makes a `released` delivery of its records alone; rejecting sets them
  aside as "rejected".
- A route's `approval` is `never`, `always` or `per-record`. In this change `per-record` holds the
  whole delivery, as `always` does, so nothing goes out unapproved; which records need approval is
  decided in issue 92 (owner, #36 question 3, 7-Dec-2026). The records hold stays for parents and for issue 92.
- `fcon.set_aside_record` (rows change): its dataset, its route (none when set aside at read, so
  for every route), the version, block and row it points to (never a copy), its key, its reason's
  kind (invalid, transform error, refused, parent missing, rejected, fetch failed) and text, and
  round 3's states: open → retrying → resolved, or back to open; open → dismissed; open →
  replaced. `block_done` resolves an open record as replaced when a newer version of its key is
  applied on its route (HC-10). Retrying makes a `released` delivery of that record.
- Rejected: one list for both (issue 31: mixes actions and permissions).

### 8. Records taken out of a delivery wait in one table, for approval or a parent

`fcon.waiting_record` (rows change): a record taken out of its delivery, pointing to its block
and row, waiting for `approval` (its hold) or for its `parent` (the parent's key and route), and
its state: waiting, released, set aside, replaced or rejected. `split_children` gives the deliver
side, for a child block, the children whose parent's cross-reference exists on the parent's route
(they go now) and records the rest as waiting. `block_done` on a parent route releases the
children waiting for the keys it applied, as one `released` delivery per child route and slice.
`expire_waiting_children` sets aside as "parent missing", naming the parent's key, every child
waiting longer than its route's `parent-wait-limit` (round 3 of point 15). A released child whose
key reached the route in a newer version meanwhile is replaced.

### 9. Cross-references and the approver grant

- `fcon.cross_reference` (rows change): one per route and `change_id` (a record's key and its
  piece), the destination's id (or none, for a destination that gives none: the row still says
  the record arrived, for parent before child), the delivery that set it. Written by
  `block_done`; a delete removes its row. An operator corrects an id with a reason, through
  `tx.update`, so the audit log keeps who, why and the old value. Kept while the dataset exists.
- API tokens get `is_hold_approver`: a token decides holds only when it and its user both have
  the grant now (as for personal data, ADR 0032), and its role is an operator's or above. The
  rights check gets `Action.DECIDE_HOLDS`, whose refusal says the grant is missing.

### 10. Until issue 82: `fcon data deliver` runs a route's deliveries in its own process

The owner's answer on issue 36 (6-Dec-2026, Q1: A). `fcon data deliver <route>`, in a project's folder,
loads the project's declarations as `fcon run` does, takes the route's destination, and works
the route's deliveries that may start, oldest first, through the ledger's services and the
shared sending rules (`fcon_sdk.core.sending`, `keys`, `pieces`): start, send each block not
done (asking a search-first destination's `find()` for a maybe-sent block), block done, finish;
a passing error ends the attempt `retried`, and the delivery stays applying for the next run; a
lasting one, or the route's last try, fails it. A reversing delivery calls the destination's
`reverse`, a new optional method of `Destination`. The other developer commands of this change
sit beside it under `fcon data`: `deliveries`, `follow`, `retry`, `skip`, `supersede`,
`replay`, `reverse`, `xref`, `set-aside`. `fcon holds` is a server command on the API (issue 57's
plumbing), as issue 57 agreed.

- Rejected: scenarios that call the services from the steps (they would not show what a person
  does, and the stand-in is what a developer uses until issue 82).

## Tables

Every table: `tenant_id` first in its key and every index; `created_at`, `created_by`, and for
rows that change `updated_at`, `updated_by`, `row_version`; fixed sets as text with a `CHECK`.
Migration `20261206T0900Z_delivery_ledger.sql`, expand-only:

| Table | Rows | Key columns and indexes |
|---|---|---|
| `fcon.route_start` | added | route, dataset, `as_of_commit`, reason; index (tenant, route) |
| `fcon.delivery` | change | route, dataset, partition, version (null for a state read), `commit_number`, kind, content, state, reason, `waits_behind_id`, `replay_of_id`, hold, package version, block size, the counts; unique (tenant, route, version) where kind is live; index (tenant, route, partition, commit_number); every reference indexed |
| `fcon.delivery_attempt` | change | delivery, number, state, error kind and message, started and ended; unique (tenant, delivery, number) |
| `fcon.delivery_block` | added | delivery, number, idempotency key, attempt; unique (tenant, delivery, number) |
| `fcon.delivery_answer` | added, by day | attempt, delivery, block number, data; split by `created_at` |
| `fcon.cross_reference` | change | route, dataset, key, `change_id`, destination id, delivery; unique (tenant, route, change_id); index (tenant, route, key) |
| `fcon.hold` | change | kind, route, dataset, delivery, state, decided by, decided at, reason |
| `fcon.set_aside_record` | change | dataset, route, version, block and row, key, reason kind and text, state, delivery |
| `fcon.waiting_record` | change | route, delivery, version, block and row, key, waits for, hold, parent key, parent route, state, released delivery |

Plus `fcon.task`'s foreign key on its delivery (owed by issue 43), and `fcon.api_token`'s
`is_hold_approver` (not null, default false).

## How it is undone

The migration only adds tables, constraints and one column with a default, so the previous
version runs on the new database: it never reads the new tables, and sealing there makes no
deliveries. Nothing is delivered by this change on its own: `fcon data deliver` is a
developer's command, and the deliver task comes with issue 82.

## Threats

- **A user with less permission decides a hold.** Only a caller with the approver grant, as a
  user and on the token, and an operator's role decides (`require`, `DECIDE_HOLDS`); refusals are
  audited. Tests: a token without the grant, a user without it, a viewer's token.
- **A caller of one tenant reaches another's deliveries, holds or ids.** Every query scopes the
  tenant through the store (`tx.execute` refuses unscoped SQL); the API takes the tenant from the
  token. Test: another tenant's hold and delivery are never found.
- **Secrets in a destination's error or answer reach the ledger.** The deliver side cleans error
  text (`fcon_sdk.boundary` secrets) before `fail` and `block_done` store it; the stand-in masks
  the project's secret values. Test: a secret in an error is stored masked.
- **A racing retry and supersede (or two workers) apply a version twice.** Every move is made at
  the row version read; `start` holds the route and slice lock; a block is marked done once
  (unique, `ON CONFLICT DO NOTHING`). Tests: two starts of one slice, a move at an old version.
- **A hold's reason, or a corrected id, injects into a page or a log.** Reasons are plain text
  checked at the API's edge (length, no control characters), as issue 57's reasons are.

## Adversarial review of the design (owner's yes, 6-Dec-2026; reviewer Claude Sonnet)

These amend the decisions above; where they differ, these win.

**Level 1, fixed in the design:**

1. **Maybe sent, from any cut-short attempt** (decision 4). The attempt records the block it is
   sending (`block_started`), committed before the destination is called. A block is maybe sent
   when any earlier attempt of the delivery started it and no `delivery_block` row exists for it,
   whatever ended that attempt (crashed, retried or failed), as `fcon_sdk.core.sending` says.
2. **An attempt holds a lease** (decision 4). A `running` attempt has `lease_ends_at`, from the
   database's clock (ADR 0029), renewed with each block. `start` refuses while another attempt's
   lease is live (*being delivered*), and ends a running attempt whose lease has passed as
   `crashed`. Every service a sender calls checks its own attempt is still the running one.
3. **No stale overwrite by a late delivery** (decisions 7, 8). A cross-reference keeps the commit
   number it was applied at (`applied_commit`). Before a block is sent, and again in
   `block_done`, a change whose key was already applied on that route at a higher commit is left
   out and counted replaced (a `released`, `catch_up`, `replay` or retried set-aside record never
   overwrites newer data). A replay is the exception the operator asked for: it is refused while
   a newer one exists (decision 5), so it never meets this case.
4. **No child is stranded by a parent racing it** (decision 8). `split_children` and the parent's
   `block_done` take the same transaction lock per parent route and parent key (sorted), and a
   child's waiting row is written under it, so a parent applied just before is seen and one
   applied just after finds the row. `fcon data deliver` also releases, each run, waiting children
   whose parent's cross-reference exists.
5. **Secrets and personal data** (Threats). The services clean every stored text (an error's
   message, a refusal's reason, an answer's reason) with the sender's masker before writing, never
   trusting the caller; payloads keep personal fields as the version's blocks do (masked on show,
   R10.5), and `follow` shows payloads only to a caller allowed personal data.

**Level 2, fixed:**

6. **One lock order, and a seal never stops on a delivery's race.** The order is: sealing locks
   (slice id order), slice counters, the dataset's progress row, route-and-slice locks (sorted),
   delivery rows (id order), cross-reference and waiting rows. A seal's automatic supersede reads
   the failed delivery `FOR UPDATE`, skips it if it has moved, and never raises "changed by
   someone else".
7. **A route start takes only the progress row lock** (decision 6, ADR 0034). Seals read routes
   after that lock, so it is enough, and it never blocks every slice's seals; the row is inserted
   when absent.
8. **A restart clears the route's old work.** Switching a route on again skips its deliveries
   still waiting, held or failed, with the reason "restarted from the current state", before its
   starting deliveries are made. Under `approval: always` every delivery the route gets is held,
   whatever its kind, except one released by a decided hold.
10. **A state delivery is frozen and pinned.** Every `state` delivery pins its commit, and the pin
   goes when the delivery reaches a final state. Its content, its key order and its block size are
   fixed at its first attempt; a delivery is superseded only before its first attempt or after it
   failed. A slice the snapshot cannot give (a lost or expired version) fails the delivery as a
   lasting error, naming it; the operator skips it or replays a later version.
11. **Ties at one commit go by id** (UUIDv7, made in order), with a unique backstop on route,
   slice, commit and kind for `starting`, `catch_up` and `moved_out`.
12. **The task's delivery reference is added `NOT VALID`**, so a development database holding a
   deliver task made before deliveries existed still upgrades.
13. **Reversing** applies only to the latest applied delivery of a route and slice. A reverse that
   fails leaves the delivery reversing, with its attempt and reason, and the next run tries again;
   later deliveries of that slice wait behind it.

**Deliberately not handled (level 3, and level 2 finding 9):** a delivery sent back to waiting
after some of its blocks were done resumes at its first block not done, with no catch-up (its done
blocks hold), so finding 9 needs nothing; a version sealed while an older release of the product
runs after a rollback gets no deliveries (the repair waits for the first real rollback need); a
`moved_out` delivery at the same commit as its slice's own `state` delivery sends the slice twice,
harmlessly; a replay already waiting for the same version is not refused; a lost version found
mid-send lets at most one more block through; a route transform changed between attempts can
change a record's pieces. `waits_behind` is computed when shown, not stored.

## Adversarial review of the design, round 2 (owner's yes, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. These amend everything above; where they differ, these win.

**Level 2, fixed:**

1. **A delete leaves a tombstone.** Applying a delete keeps the cross-reference row, marked
   deleted, with the commit it was applied at, instead of removing it; the stale-overwrite guard
   (round 1, fix 3) sees it, so a late upsert of an older commit never brings a deleted record
   back. Parent before child ignores a deleted parent. Any newer answer for a key, a delete
   included, replaces that key's open set-aside and waiting records on the route.
2. **Tries count from the last move to waiting.** The delivery keeps the attempt number its tries
   start from (`tries_from_attempt`), set by every move to waiting; a delivery sent again by an
   operator gets the route's full tries.
3. **Reversing is sent like a delivery.** `start` takes a reversing delivery as it takes a waiting
   one: an attempt with its lease under the route-and-slice lock, so two senders never both call
   the destination's `reverse`. A reverse that fails ends its attempt retried or failed and leaves
   the delivery reversing; the next run tries again. Reversing is refused while a later delivery
   of the slice is applying. Once reversed, the cross-references that delivery set are removed
   (not marked deleted), so an older version may be replayed; the hub restores nothing itself:
   what undoing means is the destination's `reverse` (R6.6).
4. **Pins go at every final state.** `ledger.move` removes a `state` delivery's snapshot pin on
   every move to applied, skipped, superseded, reversed or lost, not only in `finish`.
5. **A hold never outlives its delivery.** A held delivery that leaves held other than by a
   decision (an operator's skip, a restart) closes its hold as `withdrawn`, a state added to round
   3's hold table, for the owner to confirm at the merge. A restart also marks the route's waiting
   records replaced.
6. **Late deliveries keep their records' commits.** A `released` delivery stands at the highest
   commit of the records it carries, and the stale-overwrite guard compares each record's own
   commit; a `catch_up` stands at its failed delivery's commit.
7. **A lease is renewed while a block is in flight.** The sender renews its attempt's lease on a
   timer (every third of the lease) while the destination is called, as the engine renews a
   claim; a sender that cannot renew stops before recording the block.
8. **A state delivery reads its slice once per attempt.** Its block count is kept at the first
   attempt, and the slice's content is read once per attempt, not per block.
9. **The stand-in keeps the database address from package code, and acts as the database.**
   `fcon data deliver` removes the database's address from the environment before it imports the
   project's code. Every `fcon data` command acts with the database's own access, on the server's
   machine, as `fcon data read` does (`system:fcon-data`); rights checks apply to the API's
   `fcon holds` and, later, to the deliver task's operators.

**Deliberately not handled (level 3):** the stand-in can be pointed at a real destination by a
developer who has the database's access (as `fcon data read` can write any dataset); a child
released by its parent on a route needing approval is held again; a waiting answer from `start`
is not a try (issue 82 counts tries); two waiting copies of one key released together keep the
later commit's. The lock order of round 1 (finding 6) takes the per-parent-key locks after the
delivery rows and before the cross-reference and waiting rows.

## Adversarial review of the design, round 3 (owner's yes, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. These amend everything above; where they differ, these win.

**Level 2, fixed:**

1. **Reversing restores the cross-reference it replaced.** A cross-reference keeps the value its
   last delivery replaced (the previous id, commit, delivery and deleted mark). Reversing a
   delivery puts that previous value back, and removes the row only when that delivery made it.
   Only the latest applied delivery of a route and slice may be reversed, and none older than one
   already reversed, so one previous value is enough.
2. **A reverse has tries too.** The move to reversing sets `tries_from_attempt`. After the route's
   last try, or a lasting error, the sender stops: the delivery stays reversing with the reason
   "the reverse is stuck: <error>", its slice waits behind it, and an operator reverses it again
   (which gives it fresh tries) once the destination is fixed.
3. **Renewal stops at the route's time limit.** The renewal timer runs on a connection of its own,
   never the one recording the block, and stops renewing once the block has run longer than the
   route's `time-limit`; the sender then loses its lease and the block counts as maybe sent.
4. **A restart closes every open hold of the route.** Delivery holds and records holds are
   withdrawn. Approving a records hold carries only its records still waiting; with none left, it
   closes with no delivery.
5. **A pin per delivery; a catch-up reads the latest state.** Each `state` delivery holds a pin of
   its own (the pin's id on the delivery), so finishing one never drops another's. A `catch_up`
   stands at, and reads, the slice's last commit when the skip is made, and is pinned at once, so
   compaction cannot have passed it.
6. **A route that replaces whole slices is sent whole slices.** The stale-overwrite guard never
   leaves a record out of a `state` delivery of a replace-whole-slices route: the slice it sends is
   complete or it would delete what it leaves out.

**Level 3, decided in one line each:** a destination's `reverse` must be safe to repeat (a crash
after it reversed and before the hub recorded it calls it again), which `Destination.reverse`'s
description says; every transaction lock's key includes the tenant; rejecting a delivery hold
skips its changes for good with no catch-up, unlike an operator's skip of a failed delivery,
because the approver refused that content.

**Deliberately not handled (level 3):** tombstones are kept while the dataset exists (pruning
comes with retention, issue 37); a route restarted from the current state is not sent the deletes
made while it was off, on a route that writes by key (its page says it restarted from the current
state).

## Adversarial review of the design, round 4 (owner's yes, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. These amend everything above; where they differ, these win.

**Level 2, fixed:**

1. **The backstop covers open deliveries only.** The unique index on route, slice, commit and kind
   for `starting`, `catch_up` and `moved_out` covers only deliveries not in a final state
   (waiting, held, applying, failed, reversing), so a route switched off and on again with no seal
   between, or a second skip at the same commit, makes its delivery.
2. **A stuck reverse has two ways out**, both added to round 3's delivery table for the owner to
   confirm at the merge: reversing → reversing (an operator reverses again: fresh tries), and
   reversing → applied (an operator gives up the reverse, with a reason; the cross-references stay
   as they are).
3. **"Older" means applied earlier.** Only the delivery of a route and slice applied last may be
   reversed (by when it was applied, not by commit), so a replay applied after a reversal can be
   reversed; a refusal names the delivery that was applied later.

**Level 3, stated:** the stand-in runs the destination in its own process, so it cannot stop a call
that outlives the route's time limit; a call that returns after its lease was lost is not recorded,
and the next attempt treats its block as maybe sent (a destination neither safe to repeat nor
searchable may then be written twice: issue 82's package host kills the call at the limit). After
a `catch_up`, deliveries waiting between the failed commit and the catch-up's go first, then the
catch-up sends the whole slice again: correct, if redundant. A restart leaves an applying or
reversing delivery alone; the starting deliveries wait behind it. A piece a route's transform
stops producing keeps its old cross-reference after a reversal.

## Adversarial review of the design, round 5, the last (owner's yes, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. These amend everything above; where they differ, these win.

**Level 2, fixed:**

1. **A reverse touches only what is still its own.** Reversing restores or removes only the
   cross-references whose delivery is still the reversed one; a reference a later delivery of
   another slice set (a record that moved) is left as it is. A reverse is refused while a later
   delivery of the slice is not final and has a block done.
2. **No reverse move while a sender holds the lease.** Reversing again and giving up a reverse are
   refused while an attempt's lease is live (*being delivered*); every sender's service checks the
   delivery's state as well as its attempt, so a sender whose delivery was moved under it stops.
3. **"Applied last" is stored.** A delivery has `applied_at`, set only by the move from applying to
   applied (never by giving up a reverse); ties go by id.

**Level 3, stated:** a restart takes the route-and-slice locks before skipping, in the order of
round 1 (finding 6); a skip moves the failed delivery to skipped before it inserts its catch-up.

## Adversarial review of the design, round 6 (owner asked for it, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. Fixed: every reverse move (reverse, reverse again, give up) takes the
route-and-slice lock before it reads, so it never runs beside the next delivery's start; the
summary below now states every rule the rounds added, and its columns match the migrations.
Level 3, decided: a reverse that would clash with an open delivery of the same kind and commit is
refused naming it; restoring a previous value whose delivery has since been reversed removes the
row instead; a withdrawn hold is decided by `system:fcon-ledger`, at the move's time; an applying
delivery is ended only by a deliver run (its tries, or a lost lease's crash), never by an operator.

## Adversarial review of the design, round 7 (owner asked for it, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. Fixed: a skip whose catch-up would stand where an open `catch_up` of the route
and slice already stands at that commit reuses it, making none (it already sends the whole slice);
a delivery may be reversed only when no later delivery of its slice was reversed since it was
applied (round 3's rule, restored), and a restore clears the previous value it used, so a second
reverse in a row is refused naming the reversed delivery, never removing a record an older
delivery made. Level 3, stated: decision 6's and 7's text now point to the summary; a restart
leaves an applying delivery alone, and if it then fails, the starting deliveries wait behind it
until an operator skips it (the route's listing shows it); a block row is written exactly when the
destination's outcomes are complete, so "no block row" and `fcon_sdk.core.sending`'s "no full
outcomes" mean the same.

## Adversarial review of the design, round 8 (owner asked for it, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. Fixed (level 2): a held delivery never supersedes: the seal's automatic
supersede passes over a version whose delivery is made held, and an operator's supersede by a held
delivery is refused naming why, so rejecting it can never lose the failed one's content. Level 3,
decided: a restart whose starting delivery would stand where an open one of the route and slice
already stands at that commit reuses it, as a catch-up does; a skip of any delivery that has an
attempt (failed, or held after failing) gets a catch-up; a `released` delivery whose records'
version was lost fails as a lasting error naming the version. A reversed delivery does not count
as "applied last", so once D2 is reversed, an earlier D1 cannot be reversed (the operator replays a
corrected version instead): deliberately not handled.

## Adversarial review of the design, round 9 (owner asked for it, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. Fixed (level 2): a `released` delivery that ends without being applied
(skipped, superseded or lost) gives its records back: its set-aside records return to open and its
waiting children are set aside ("released delivery skipped"), or are marked replaced by a restart;
a skip makes a catch-up when the delivery has an attempt or superseded another; a restart's skips
make no catch-up, since its starting deliveries cover the slice; the summary now describes a
`released` delivery's content, slice and commit. Level 3, decided: a delivery goes waiting or
failed → held only when the route's approval is switched to `always` while it waits, and rejecting
such a hold on a delivery that superseded another, or is a catch-up, gives a catch-up; the
stale-overwrite guard applies to a replay too (a record that moved and was applied in its new
slice at a higher commit is counted replaced, not sent); reusing an open starting delivery that is
applying keeps its frozen content, the same as a fresh start at that commit; ties by id at one
commit occur only among the kinds the open backstop covers, so ids made on two servers in the same
millisecond cannot invert an order that matters.

## Adversarial review of the design, round 10 (owner asked for it, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. Fixed (level 2): rejecting a held `catch_up` makes no further catch-up, so an
approver can refuse a slice for good (only a rejected delivery of another kind that has an attempt
or superseded another gets one, itself held on such a route); a `released` delivery is one release,
its content fixed when it is made: a later release makes a new delivery and nothing is ever added
to an existing one. Level 3, decided: switching a route's approval to `always` holds its waiting
and failed deliveries, each with a hold, and switching it away leaves held ones held; a waiting
record set aside gets a set-aside record row (the one an operator retries or dismisses), with the
reason kind `parent_missing` for a child past its limit, `rejected` for records an approver
refused, and the new kind `skipped` for records whose released delivery was skipped (the
migration's check widened); retrying a set-aside record with no route (set aside at read) is
refused until reads set records aside (issues 37 and 82); only a failed delivery is superseded
(round 1 fix 10's "before its first attempt" is withdrawn). Deliberately not handled: a starting or
catch-up delivery sends the slice's current state, records an approver once rejected included, if
the route's approval was since switched off; a release older than this change that made deliver
tasks naming deliveries does not exist, so the task's delivery reference cannot break a rollback.

## Adversarial review of the design, round 11 (owner asked for it, 6-Dec-2026; reviewer Claude Sonnet)

Level 1, fixed: round 10's reason kind `skipped` must be allowed by the set-aside record's check;
the second migration widens it, as it widens the hold's states, and the summary lists it (the
build was still applying round 10). Level 2, fixed: setting a record aside on a route and key that
already has an open set-aside record reuses that row (its reason and version updated), so a
catch-up never makes a second open row for one key; approving a held delivery that had failed sends
it to waiting with the route's full tries, its earlier failure kept in its attempts. Level 3,
stated: a delivery held under `approval: always` stays held when approval is switched away, and the
route's listing says approval is no longer required; a set-aside record retried on a route needing
approval makes a held released delivery, so it takes a second decision.

## Adversarial review of the design, round 12 (owner asked for it, 6-Dec-2026; reviewer Claude Sonnet)

No level 1 finding. Fixed (level 2): one open set-aside record per tenant, route (none for a record
set aside at read) and key is a partial unique index over open rows, written with
`ON CONFLICT DO UPDATE` (convention 13), so two set-asides racing make one row; the row keeps the
record of the higher commit: an older record set aside again is counted replaced and leaves the row
as it is. Level 3, stated: a set-aside record returned to open by a skipped released delivery has
its released delivery cleared; a held delivery keeps its slice waiting until an approver decides or
an operator skips it, and a held `state` delivery keeps its pin meanwhile; a delivery's tries count
from `tries_from_attempt`, not from its first attempt.

## The design as it stands after twelve rounds

The sections above are kept as the review's record. This summary is what the build follows.

**Locks, in this order:** sealing locks (slice id order); slice counters; the dataset's progress
row; route-and-slice transaction locks (sorted); delivery rows (id order); per-parent-key locks
(sorted); cross-reference and waiting rows. Every transaction lock's key includes the tenant. A
route start or restart takes the progress row lock, then the route-and-slice locks. `start`, and
every reverse move, take the route-and-slice lock before they read.

**Delivery states** (round 3's table, plus the moves marked *new*, for the owner to confirm):
waiting → applying → applied; applying → failed; failed → waiting (retry); waiting or failed →
held; held → waiting (approved) or skipped (rejected, or withdrawn by a skip or restart); failed →
superseded (never by a held delivery); waiting, held or failed → skipped; applied → reversing → reversed; *reversing → reversing*
(reversed again, fresh tries); *reversing → applied* (a reverse given up, with a reason); any →
lost. Done for ordering: applied, skipped, superseded, reversed, lost. **Hold states:** waiting →
approved, rejected or *withdrawn* (decided by `system:fcon-ledger`).

**Rules the rounds added:**
- Sending: an attempt holds a lease from the database's clock, renewed on a timer on a connection
  of its own, stopping at the route's time limit; `start` refuses while another lease is live and
  ends an expired one as crashed. An attempt records the block it is sending before the call; a
  block any earlier attempt started and no block row marks done is maybe sent. Every sender
  service checks its attempt, its lease and its delivery's state.
- Tries count from `tries_from_attempt`, set by every move to waiting or reversing.
- A `state` delivery has a snapshot pin of its own, removed by every move to a final state; its
  block count, key order and content are fixed at its first attempt and read once per attempt.
- Cross-references keep the commit applied at, a deleted mark (tombstone) and the value their last
  delivery replaced. A change whose key the route holds at a higher commit is left out and counted
  replaced, except in a `state` delivery of a route that replaces whole slices.
- Reversing is sent like a delivery (attempt, lease, tries; stuck after the last try, with its
  reason). Only the delivery of a slice applied last (`applied_at`, ties by id) may be reversed,
  not while a later one is applying or has a block done, and not when a later delivery of the
  slice was reversed since it was applied. A reverse restores the previous value of
  only the references still its own, or removes those it made; a previous value from a delivery
  since reversed is removed instead; a restore clears the previous value it used. A destination's `reverse` must be safe to repeat.
- Holds: under `approval: always` every delivery is held, except one released by a decided hold;
  switching approval to `always` holds the route's waiting and failed deliveries, and switching it
  away leaves held ones held. Rejecting a held `catch_up` makes no further catch-up. Approving a held delivery that had failed
  sends it to waiting with full tries.
  A held delivery leaving held other than by a decision withdraws its hold. Approving a records
  hold sends only its records still waiting.
- A restart takes the locks above, withdraws the route's holds, skips its waiting, held and failed
  deliveries ("restarted from the current state"), marks its waiting records replaced, then makes
  its starting deliveries, reusing an open one already standing at that commit; a restart's skips
  make no catch-up. A skip of a delivery that has an attempt, or that superseded another, moves it to
  skipped, then makes its catch-up at the slice's last commit, pinned, or reuses the open catch-up already standing there. Any newer answer for a key replaces its open
  set-aside and waiting records.
- Every stored text is cleaned by the services with the sender's masker; `follow` shows payloads
  only to a caller allowed personal data. `fcon data deliver` removes the database's address from
  the environment before importing package code.

**Columns added by the rounds:** on `delivery_attempt`, `lease_ends_at` and `block_started`; on
`delivery`, `block_count` (kept at the first attempt), `tries_from_attempt`, `applied_at`,
`superseded_by_id` and the snapshot pin's id; on `cross_reference`, `applied_commit`, `is_deleted`
and the previous value (`prev_dest_id`, `prev_applied_commit`, `prev_delivery_id`,
`prev_is_deleted`); on `set_aside_record`, `released_delivery_id`; `hold.state` takes `withdrawn`;
`set_aside_record.reason_kind` takes `skipped`.
A delivery has no hold column (the hold names its delivery) and no stored `waits_behind` (computed
when shown). The unique backstop on route, slice, commit and kind for `starting`, `catch_up` and
`moved_out` covers open deliveries only. They are in the migrations
`20261206T0900Z_delivery_ledger.sql` and `20261206T1500Z_delivery_references.sql`.

**Released deliveries:** content `records`, no version; one per release, route and slice, its
content fixed when made (a later release makes a new one, never adds to it), carrying the
records a decided hold, a retried set-aside record or an applied parent released (found through
`released_delivery_id` on their rows). Ending without being applied (skipped, superseded, lost)
gives its records back: set-aside records to open, waiting children set aside with the reason kind
`skipped`, or replaced by a restart. A waiting record set aside always gets a set-aside record row; setting aside a key that already has
an open row on the route reuses that row (a partial unique index over open rows per tenant, route
and key, written `ON CONFLICT DO UPDATE`), keeping the record of the higher commit; a row returned to
open has its released delivery cleared.

**What each kind stands at:** `live` and `replay`, its version's commit; `starting`, the dataset's
last commit when the route started; `catch_up`, the slice's last commit when the skip was made;
`moved_out`, the moving version's commit; `released`, the highest commit of its records (each
record guarded by its own).
