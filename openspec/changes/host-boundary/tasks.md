No scenarios in this change (proposal, Capabilities): every task below is pinned by inner tests.
The host runs as a real process wherever isolation or a crash is the point; the supervisor's
fenced writes run against a real Postgres, marked as needing the database (convention 8).

## 1. Frames and blocks (design decisions 1 and 4)

- [ ] 1.1 Frames: a JSON header and an optional body, each length-prefixed; a header or body over its cap is refused before it is read; a stream that ends mid-frame, a header that isn't a JSON object with a `type`, are refused
- [ ] 1.2 The stored blocks' column encoding moves into `fcon_sdk.boundary.columns`; the server's block tests pass unchanged
- [ ] 1.3 A crossing block: records with their source keys and shape-check reasons, cursor, deletes, last mark and call count, in and out unchanged (decimals, times, dates, nested values); a `_fcon_` field refused; a body over the block cap refused on encoding
- [ ] 1.4 `Block` takes an Arrow table as its records (round 3); pyarrow joins `fcon-sdk`'s dependencies (ADR 0031)

## 2. Secrets (design decision 5)

- [ ] 2.1 The redactor replaces each exact secret value of four characters or more, in text and in nested values
- [ ] 2.2 The secrets for a task are only those the connector's settings schema names, from the values given; a name not declared is never handed over

## 3. The host (design decisions 2, 3 and 7)

- [ ] 3.1 The host's environment holds only the allowlisted variables, never `FCON_*`
- [ ] 3.2 A read end to end in a real host process: each block's records transformed, keyed by source key, shape-checked (invalid marked, not dropped), sent; the host waits for each answer; `end` done after the last block
- [ ] 3.3 A package's `print` goes to standard error, never into the frames
- [ ] 3.4 A contract the library doesn't support, a module that can't be imported, a dataset not declared: a lasting `end` naming it
- [ ] 3.5 How a read ends: `Retry` passing with its wait; another exception passing; `Fail` and programming errors lasting with the traceback; all with secrets stripped
- [ ] 3.6 `ack` with cancel: `ctx.cancelled` set, the read stops at the boundary, `end` cancelled; `stop`: the host ends without reading further
- [ ] 3.7 `MemoryError`: a `crash` out of memory, and the host exits
- [ ] 3.8 A block over the cap: a lasting `end` naming the block size setting

## 4. The `ctx` client

- [ ] 4.1 Settings resolved in the host from the claim's project and environment values and the handed-over secrets; a resolving error is a lasting `end`
- [ ] 4.2 Log lines reach the supervisor as frames, secrets stripped
- [ ] 4.3 `ctx.lookup(name).get(key)` and `.get_many(keys)`: one round trip per batch, cached until the next block
- [ ] 4.4 `ctx.http`: http and https only; each call's cost counted and reported with the next block; `Retry` (honouring `Retry-After`) for a timeout, a refused connection, 408, 425, 429 and 5xx; other answers returned

## 5. The supervisor's read session (design decisions 6 and 7)

- [ ] 5.1 `Read.add_block` takes a fence called first in the block's transaction; a raise rolls the block back
- [ ] 5.2 A read task through a real host into open versions: every block written with the cursor, the lease renewed in the same transaction, the ending `done` with the counts
- [ ] 5.3 The second shape check and the key-unchanged check set a record aside with its reason; the rest of the block is written
- [ ] 5.4 A cancel flag on the task: the next `ack` carries it and the session ends cancelled
- [ ] 5.5 A lease lost between two blocks: the block is not written, the host is told `stop`, the session ends with lease lost
- [ ] 5.6 Lookups answered through the `Lookups` interface; log lines stripped again and logged; a forged frame (unknown type, over the cap, undecodable) ends the task lasting and stops the host
- [ ] 5.7 Crash kinds: `out_of_memory` from the host; `stopped`, `time_limit`, `signal` and `exited` from the exit; whether each was caused by the task
- [ ] 5.8 The session's log line when it ends, never a secret or a claim token

## 6. Docs

- [ ] 6.1 `docs/architecture.md`: the host and the supervisor, and what crosses between them
- [ ] 6.2 Scope notes on #53: what #45, #36, #46 and build 6 take from here
