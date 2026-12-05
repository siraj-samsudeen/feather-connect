# 0033. The delivery ledger: a delivery per route, slice and commit, each block marked done once

- Status: proposed
- Date: 2026-12-06
- Decision-makers: the project owner (to decide at the merge of issue #36)
- Decided in: issue #36 (build c of issue #31, points 6, 7, 9, 14 and 15)

## Context and Problem Statement

Issue 31 agreed that every version takes effect on every route once, in order per route and
slice, with a ledger of deliveries, attempts and the destination's answers, and that a crash
between writing and recording never sends twice. It left the shape of the rows to the build:
what a delivery stands for when it sends a slice's state rather than a version (a new route's
start, a superseding version, a skipped failure), how order is decided, and how "done once" is
kept.

## Considered Options

- A delivery row per route, slice and commit number, sending either its version's changes or the
  slice's state as of its commit (read from the snapshot); order by commit number per route and
  slice; one `delivery_block` row per block, unique, inserted with `ON CONFLICT DO NOTHING` in the
  transaction that stores the block's answers and cross-references.
- Starting and catch-up points as versions of kind "starting", numbered in their slice.
- A "blocks done" counter on the delivery.

## Decision Outcome

Chosen option: the first. A route's starting point, a catch-up after a skipped failure, and a
superseding version all send the slice's state as of a commit, so they need no copy of a record
and no number in a slice's sequence that every route would see. Order by commit number holds for
every kind of delivery, replays included. A unique block row makes "done once" a constraint, not
a convention, and names which blocks are done; the counter could lose an update to a racing retry
and could not say which.

### Consequences

- Good: the deliver task (issue 82) resumes at the first block without a row; the idempotency key
  is the delivery and the block number, the same on every retry.
- Good: answers and payloads are compressed blocks per attempt and block, split by day like record
  blocks (ADR 0023), so they expire by dropping a day (issue 37).
- Bad: a `state` delivery's blocks depend on the block size, so the delivery keeps the size of its
  first attempt.
- Bad: a delivery that sends a state pins its commit in the snapshot until it is done.
