## Context

Issue 49 is the SDK's agreed design: points 1 to 8 amended by six review rounds (later rounds
win). Round 3's interfaces and ownership table, as amended by rounds 4 to 6, are the contract.
This change is its build 4 (issue 53): the boundary between a package host, which runs only
package code, and the supervisor, which does all database work (#42 point 6).

Already built: the contract types, `fcon_sdk.core` and the in-memory engine (#50 to #52); the
engine's tasks, claims, leases and fenced endings (#43, `fcon_server.engine`); reading into open
versions block by block (#35, `fcon_server.data.reading`). Being built beside it: the workers
(#45), which start, watch and kill hosts and call the engine. This change gives #45 the two ends
of the wire and the checks on each; #45 gives them a process pool and a claim loop.

```mermaid
flowchart LR
    subgraph worker["Worker process (fcon-server)"]
        loop["Claim loop (#45)<br/>claims, starts and kills hosts"]
        session["Read session (this change)<br/>fcon_server.hosting"]
        engine["Engine (#43)<br/>renew, finish, retry, fail"]
        reading["Reading (#35)<br/>open versions, blocks"]
    end
    subgraph host["Package host process (one per package version)"]
        hostloop["Host (this change)<br/>fcon_sdk.boundary"]
        pkg["Package code<br/>sources, transforms"]
    end
    pg[("Postgres")]
    api(["Other systems' web APIs"])
    loop -->|"a claimed read task"| session
    session <-->|"frames on stdin and stdout:<br/>JSON headers, Arrow IPC bodies"| hostloop
    hostloop --> pkg
    pkg -->|"ctx.http, counted"| api
    session -->|"each block: renew, then write"| engine
    session --> reading
    engine --> pg
    reading --> pg
```

## Goals / Non-Goals

**Goals:** a read task runs end to end across a real process boundary: the host reads, transforms
and checks; the supervisor checks again and writes each block fenced; secrets reach only the task
that owns them and leave no trace; every way a task can end is classed for the engine.

**Non-goals:** the host pool, the kill margin, heartbeats, time limits and the crash count on the
task (#45); budgets acting on the counted calls (#46); pinning a lookup's commit number and route
transforms (build 6); the deliver direction (needs #36's deliveries); storing set-aside records
(no table yet); where an environment's secret values are kept (area 2).

## Decisions

### 1. A frame is a JSON header and an optional Arrow IPC body, each length-prefixed and capped

Each message is: the header's length (4 bytes), the header (UTF-8 JSON: its `type` and its
fields), the body's length (4 bytes), the body (an Arrow IPC stream, or nothing). A reader checks
each length against its cap (64 KiB for a header; the block cap, 32 MiB by default, for a body)
before it reads a byte of it, so a host can't make the supervisor allocate more than the cap.

- Rejected: pickle, which runs code from the other side when it is read: a package could take
  over the supervisor. Nothing from a host is ever unpickled.
- Rejected: everything as Arrow, with control messages as schema metadata: an acknowledgement or
  a log line would be an empty table. Rejected: gRPC or HTTP between the two: a server inside the
  host and a dependency, for two processes joined by a pipe.

### 2. The wire is the host's standard input and output; the host moves its fd 1 to standard error

The supervisor starts the host with pipes. At start the host keeps a private copy of file
descriptor 1 for frames and points fd 1 at standard error, so a package's `print`, or a C library
writing to fd 1, can't corrupt the frames. #45 reads standard error with an output cap, through
the secret stripper (decision 5).

- Rejected: a local socket (a port or a path to manage and protect, no gain); a second pipe on an
  extra descriptor (not portable to Windows, where developers run it).

### 3. One block in flight: the host waits for the supervisor's answer at every block boundary

After each block the host waits for `ack` (go on, carrying whether a cancel was asked for) or
`stop` (the lease was lost, or the block was refused). This is the block boundary of #42 and #49:
fencing, cancel, and later budget waits (#46) all act there, and the host never reads ahead of
what the supervisor has stored. A cancel sets `ctx.cancelled` and closes the connector's
generator; the host ends the task as cancelled.

- Rejected: streaming blocks without answers: a cancel or a lost lease would be seen blocks late,
  and the host would read records the supervisor then throws away. The cost is one round trip per
  block (well under a millisecond on a pipe), against blocks of thousands of records.

### 4. One column encoding for stored blocks and crossing blocks, moved into the flow library

The stored blocks' encoding of record fields (typed columns where every value shares one simple
type, else JSON text marked `fcon.json`; decimals, times and dates kept exactly) moves from
`fcon_server.data.blocks` to `fcon_sdk.boundary.columns`; the server's block format imports it
and is unchanged byte for byte. A crossing block adds two hub columns: `_fcon_source_key` (the
key the record was read with, before the transforms; round 6) and `_fcon_invalid` (the host's
shape-check reasons, or null; round 5). A field named `_fcon_…` is refused, as in stored blocks.

- Rejected: a second encoding for the wire: two ways to spell a decimal, and records that cross
  one way and are stored another.

### 5. Secrets: the supervisor picks them from the catalog, hands them over per task, and both sides strip them

The secret names a package may have are those its settings schemas name (`x-fcon-secret`), read
from the catalog the install wrote, never asked for by the host. For a task the supervisor sends
only those of the task's own connector, in the `read` message; the host resolves them into the
connector's settings and keeps them nowhere else. A `Redactor` built from the task's values
replaces each exact value (of four characters or more) with `****` in every log line, error and
reason, in the host before it sends and in the supervisor again on receipt, since package code
can bypass the host's own logger.

- Rejected: the host asking for a secret by name when it needs it: a package could ask for any
  name. Rejected: stripping encodings of a value too (base64, URL-quoted): unbounded, and the
  design (#49 round 1) asks for exact values.

### 6. Each block's write renews the task's lease in the same transaction

The supervisor writes a block through `Read.add_block`, which takes a `fence` called first in
the block's transaction; the read session's fence is the engine's `renew`. A stale token raises
`LeaseLostError` and rolls the block back; the renewal's cancel flag is the `ack`'s. So a zombie
supervisor writes nothing after its lease is lost, and no second query is needed for the flag.

- Rejected: relying on #45's 10-second renewal alone: a supervisor paused past its lease could
  still write the block it was holding.

### 7. How a task ended is classed by whoever saw it end

The host sends `end` with one of: done, cancelled, passing (`Retry`, with its wait; an
unclassified exception), lasting (`Fail`; a programming error, with the traceback). It sends
`crash` with `out_of_memory` when it catches `MemoryError`, then exits. When the host ends with
no `end` or `crash`, the supervisor classes the exit: `stopped` (it killed the host itself, for a
lost lease or a stopping worker: not caused by the task), `time_limit` (killed for the time
limit), or `signal` / `exited` (anything else). All but `stopped` are caused by the task and count
towards #42's three; #45 keeps the count.

A host that breaks the protocol (an unknown message, a frame over the cap, a block that doesn't
decode) ends the task with a lasting error and is stopped: package code that forged a frame is
not given another try.

### Supporting choices

- **Settings at the claim.** The `read` message carries the connector's project and environment
  values, read when the task was claimed (#49 round 2); the host resolves them with
  `Settings.resolve`, so the layers and errors are the SDK's.
- **Lookups.** `ctx.lookup(name).get(key)` and `.get_many(keys)` ask the supervisor and cache
  every answer in the host until the next block; `get_many` is the batched path. The supervisor
  answers through a `Lookups` interface; the one backed by the snapshot, pinned, is build 6's.
- **The shared web client.** `ctx.http.request(method, url, …, cost=1)` on the standard library
  (no new dependency): http and https only, a timeout, a `Retry` for a timeout, a refused
  connection, 408, 425, 429 and 5xx (honouring `Retry-After`), every other answer returned. Each
  call adds its declared cost to the count sent with the next block (R13.2, R13.10).
- **The host's environment.** Only an allowlist of the parent's variables (the path, the
  temporary folder, the locale, and on Windows the system root) plus `PYTHONPATH` for the
  package; never `FCON_*`.

## Threats

The package host is untrusted code (`security-baseline`); this change is where isolation holds.

- **Package code reading the database or the server's secrets** (R2.17): the host's environment
  holds no `FCON_*` variable and no database address; tested by a host task that reads its own
  environment.
- **What the environment does not cover:** the host runs as the worker's own user, so it could
  read the worker's files or, on Linux, its process's environment. It starts in an empty folder
  of its own (so not beside a development `.env`), but real separation from the worker needs a
  user or a container of its own: the deployment's and #45's (review round 1).
- **Package code reading another package's secrets:** only the task's connector's declared
  secrets are sent, chosen from the catalog; tested with two connectors.
- **A secret in a log, an error or a stored record:** stripped in both processes; tested with a
  connector that logs, raises and returns its secret.
- **A hostile host attacking the supervisor:** no unpickling; caps checked before reading, and a
  block's size checked again batch by batch as it is read; only the column types a host writes;
  NaN, infinities and over-deep JSON refused; frames validated by type; a protocol break is
  lasting and stops the host; its output read in bounded lines. Tested with forged frames.
- **Frames or secrets one task leaves in a host reaching its next task:** package code shares
  the host's process and can forge frames, so a host serves one tenant only (#45; review round 2).
- **A host storing records of another shape or key:** the supervisor's second shape check and
  key-unchanged check; tested with a host that skips its own checks.
- **A zombie supervisor writing a block after losing its lease:** decision 6; tested with a
  reclaim between two blocks.

## Risks / Trade-offs

- [A round trip per block] → Small against a block's work; the block size is a setting.
- [Stripping exact values misses a transformed secret] → The design's rule; `Secret` prints
  masked, and connectors use the shared client.
- [Moving the column encoding could change stored bytes] → The server's block tests stay as they
  are and must pass unchanged.
- [More than the 600-line soft limit] → One boundary, two ends: splitting it would leave a wire
  with one end. Named in the PR.

## Migration Plan

No migration. Nothing on a live server starts a host until #45, so undoing this change is
leaving it unused.

## Open Questions

- None for the owner so far. Scope notes for #45, #36 and build 6 are posted on #53.
