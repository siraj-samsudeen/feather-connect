# 0034. A route starts, and restarts, from the snapshot as of the dataset's last commit

- Status: proposed
- Date: 2026-12-06
- Decision-makers: the project owner (to decide at the merge of issue #36)
- Decided in: issue #36 (issue #31 point 7 and round 2, fix 4)

## Context and Problem Statement

A route added to a live flow first receives the latest state of each slice, then follows live
(R3.11, HC-11); a route switched off and on again restarts the same way (issue 31, round 2). The
start must neither miss a version sealed while it is being made nor send one twice.

## Considered Options

- When the catalog records a route new to its dataset, or an operator switches a route on again:
  take every slice's sealing lock in id order, then the dataset's progress row lock, read the last
  commit N, make a "starting" delivery of each slice's state as of N, pin N, and record the start.
  Seals read the routes after the same progress lock, so a seal either commits before (and is in
  N) or sees the route (and makes its delivery for N + 1).
- A starting version copied into record blocks for the route.
- Deliveries kept for a switched-off route and sent on its return.

## Decision Outcome

Chosen option: the first, because the snapshot already holds each slice's state as of any kept
commit, the locks are the ones sealing already takes in the same order (ADR 0024), and issue 31
rejected keeping deliveries for a switched-off route.

### Consequences

- Good: a start copies no record; a route's page can say when it restarted (`fcon.route_start`).
- Bad: adding a route waits for any seal in progress on that dataset.
