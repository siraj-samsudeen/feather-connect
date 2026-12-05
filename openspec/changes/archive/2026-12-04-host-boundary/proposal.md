## Why

A package's code (its connectors and transforms) must never reach the database, the server's
secrets or another package's secrets (R2.17, convention 16), and a broken or hostile package must
not be able to corrupt what the hub stores. Issue 42 point 6 gives each package version a host
process that runs only package code, beside a supervisor that does all database work. Issue 49
(rounds 2 to 6) settled what crosses between the two. This change (issue 53, the SDK's build 4)
builds that crossing, so the workers (#45) can run a real read through it.

What people get, once the workers run it: a package sees only its own secrets, for the task that
needs them, and never finds them echoed in a log, an error or a stored record; a package that
skips the hub's checks still cannot store a record of the wrong shape or under another key; a
cancelled or lost task stops at its next block, writing nothing more; and every connector calls
web APIs through one client that counts its calls for the budgets (R13.10).

## What Changes

- **Blocks cross as Arrow IPC with a size cap** (#49 round 2 fix 2). The host turns each block a
  connector yields (dicts, or an Arrow table) into one Arrow IPC frame: the records after the
  dataset transforms, each beside its source key (round 6), with the host's shape-check reason
  for a record that fails it (round 5), plus the read cursor, the deletes and the last mark. A
  frame over the cap is refused on both sides, before it is read.
- **The host.** A process the supervisor starts with an environment that holds no database
  address and no server secret. It imports the package, refuses a contract it does not support,
  runs the read and the dataset transforms, and waits at each block boundary for the
  supervisor's answer. Anything the package prints goes to the error stream, never into the
  frames.
- **The `ctx` client** (#49 round 1): the settings values read at the claim, resolved in the
  host; the secrets the supervisor hands over; a logger whose lines go to the supervisor;
  `ctx.lookup(name)`, answered by the supervisor, one round trip per batch of keys and cached in
  the host for the block; `ctx.http`, the shared web client, which counts each call's declared
  cost and reports the count with each block; `ctx.cancelled`.
- **Secrets per task.** The supervisor hands the host only the secrets the package's own
  settings declare (read from the catalog, never from the host), for one task. The exact values
  are stripped from every log line, error and payload, in the host and again in the supervisor.
- **Errors and crashes.** The host classes how a task ended (#49 round 2 fix 1, round 3 fix 4):
  `Retry` and an unclassified exception are passing; `Fail` and a programming error (`TypeError`,
  `KeyError`, `AttributeError`, `NameError`) are lasting, with the traceback; running out of
  memory is reported as a crash before the host exits. The supervisor classes a host that ended
  without saying why, from its exit: a crash caused by the task (out of memory, a signal the
  supervisor didn't send, the time limit) or not (the supervisor stopped it for a lost lease, or
  the worker is stopping).
- **The supervisor's checks.** Each block is checked again on arrival: the shape check (round 4)
  and the key-unchanged check (round 6), a failing record set aside with its reason.
- **Fencing at block boundaries.** Each block is written in its own transaction with a renewal of
  the task's lease, fenced by its claim token (#42 round 2), so a lost lease writes nothing; the
  renewal's cancel flag goes back to the host in the same answer, so a cancel stops the read at
  that block.
- **ADR 0031:** the flow library depends on pyarrow (round 3's `Block` takes an Arrow table).

How we will know it is broken: the supervisor logs one line per read task that ends (tenant,
task, dataset, blocks, records, set-aside count, calls, and how it ended or the crash kind),
never a secret or a claim token; each set-aside record is logged with its key and reason, never
its content. Nothing measured and no alert yet: no worker runs a host on a live server until #45.

## Capabilities

### New Capabilities

None in this change. Nothing a person can watch runs a host yet, so its behaviour is pinned by
inner tests, with a real host process for the isolation tests, as engine-core (#43) did. The
scenarios come with the workers (#45), the first piece a person can watch run.

### Modified Capabilities

None.

## Impact

- Code: `fcon_sdk.boundary` (the frames, the block codec, the host, its `ctx` and the shared web
  client, the secret stripper), used by both sides; `fcon_server.hosting` (the supervisor's side
  of one read task: the handover, the checks, the fenced writes, the crash kinds). The stored
  blocks' column encoding moves from `fcon_server.data.blocks` into the flow library, so the
  stored and the crossing records are encoded by one function.
- Tests: inner tests; the host runs as a real process wherever isolation or a crash is the point;
  the fenced writes against a real Postgres (convention 8).
- Dependencies: pyarrow becomes a dependency of `fcon-sdk` (already locked for the server, ADR
  0021); ADR 0031.
- Docs: `adr/0031`; `docs/architecture.md` (the host and the supervisor).
- Undoing it: nothing on a live server calls it until #45; no migration.
- Not in this change: starting, restarting and killing hosts, the kill margin, heartbeats, time
  limits and counting crashes on the task (#45); budgets that act on the counted calls (#46);
  which commit number a lookup is pinned to (build 6, which also brings route transforms); the
  deliver direction (`write`, `find` and outcomes across the boundary), which needs the ledger's
  deliveries (#36); storing set-aside records, which has no table yet; where the environment's
  secret values are kept (area 2).
