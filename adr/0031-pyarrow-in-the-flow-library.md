# 0031. The flow library depends on pyarrow; blocks cross the host boundary as Arrow IPC

- Status: accepted
- Date: 2026-12-04
- Decision-makers: the project owner (accepted 4-Dec-2026)
- Decided in: issue #49, round 2 fix 2 and round 3's interfaces (`Block(records: Iterable[dict] | pa.Table, …)`); built in issue #53

## Context and Problem Statement

A package host runs a connector's read and sends each block to the supervisor, which stores it
(#42 point 6). Issue 49 agreed that a block crosses as Arrow IPC with a size cap, and that a
connector may yield an Arrow table as well as dicts. The host is a process of the package's own
environment, which installs the flow library (`fcon-sdk`) and the package's dependencies, never
the server. Until now only the server depended on pyarrow (ADR 0021), to store blocks as Parquet.

## Considered Options

- `fcon-sdk` depends on pyarrow; blocks cross as Arrow IPC, encoded by the flow library.
- pyarrow as an optional extra of `fcon-sdk`, with blocks crossing as JSON lines without it.
- Blocks crossing as JSON lines only, turned into Arrow by the supervisor.

## Decision Outcome

Chosen option: "`fcon-sdk` depends on pyarrow", because round 3's contract names `pa.Table` in a
`Block`, every host must speak the one wire format, and Arrow IPC keeps a record's types
(decimals, times, dates) exactly as the stored blocks do, through one column encoding the flow
library now holds and the server imports (ADR 0025's direction). It is the same package and
version as ADR 0021's, already locked for the workspace, so the lock file gains no new package.

### Consequences

- Good, because a record is encoded once, by one function, whether it crosses or is stored.
- Good, because a connector that already has an Arrow table (from a database driver or a file)
  yields it as it is.
- Bad, because every package environment installs pyarrow (about 28 MB), small packages too.
- Bad, because a package that pins another pyarrow version must agree with the flow library's
  range; the range stays wide (`>=26.0.1`).
- Rejected: an optional extra, which gives two wire formats to keep and test; JSON lines only,
  which loses exact types on the way and breaks round 3's `pa.Table` blocks.
