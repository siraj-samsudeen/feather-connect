# 0029. Leases and every expiry use the database's clock

- Status: accepted
- Date: 2026-12-01
- Decision-makers: the project owner (accepted 3-Dec-2026)
- Decided in: issue #42, point 3 and review rounds 1 and 2; built in issue #43

## Context and Problem Statement

Convention 12 says times come from the clock object and SQL never calls `now()`. Leases are
compared across servers: if one server's clock runs a few seconds ahead, it sees another server's
lease as expired and takes the task while its owner still works on it. The same holds for every
time several servers compare: "not before", retry waits, budget windows, heartbeats, inbox claims,
the leader check and connection hours.

## Considered Options

- The database's clock for every expiry several servers compare, through
  `statement_timestamp()`; the application's clock for everything else.
- The application's clock everywhere, with servers kept in step by NTP.
- `now()` or `clock_timestamp()` as the database's clock.

## Decision Outcome

Chosen option: "the database's clock for every expiry, through `statement_timestamp()`", because
one clock cannot disagree with itself. The exception covers leases, "not before", retry waits,
budget windows, heartbeats, inbox claims, the leader check, connection hours and the close of a
day's run; SQL sets and compares them with `statement_timestamp()`. Everything else follows
convention 12 unchanged: `created_at`, `updated_at` and the audit log come from the clock object,
and what a schedule means in local time (which day, which start) is the application's clock.

`statement_timestamp()` is fixed for one statement, so the claim compares every row against one
time and can use its index; `now()` stays at the transaction's start, so a lease set late in a
transaction would start in the past; `clock_timestamp()` changes for every row.

### Consequences

- Good, because two servers with clocks a few seconds apart cannot both own a task.
- Bad, because tests cannot move this clock by hand: they use short leases, or set "not before"
  and lease ends in the past.
- Bad, because a task's times come from two clocks (its lease from the database's, its
  `updated_at` from the application's); the page that shows them says which.
