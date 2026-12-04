No scenarios in this change (proposal, Capabilities): every task below is pinned by inner tests.
The host runs as a real process wherever isolation or a crash is the point; the supervisor's
fenced writes run against a real Postgres, marked as needing the database (convention 8).

## 1. Frames and blocks (design decisions 1 and 4)

- [x] 1.1 Frames: a JSON header and an optional body, each length-prefixed; a header or body over its cap is refused before it is read; a stream that ends mid-frame, a header that isn't a JSON object with a `type`, are refused
- [x] 1.2 The stored blocks' column encoding moves into `fcon_sdk.boundary.columns`; the server's block tests pass unchanged
- [x] 1.3 A crossing block: records with their source keys and shape-check reasons, cursor, deletes, last mark and call count, in and out unchanged (decimals, times, dates, nested values); a `_fcon_` field refused; a body over the block cap refused on encoding
- [x] 1.4 `Block` takes an Arrow table as its records (round 3); pyarrow joins `fcon-sdk`'s dependencies (ADR 0031)

## 2. Secrets (design decision 5)

- [x] 2.1 The redactor replaces each exact secret value of four characters or more, in text and in nested values
- [x] 2.2 The secrets for a task are only those the connector's settings schema names, from the values given; a name not declared is never handed over
- [x] 2.3 (added) The host's output is masked of every secret that host was ever handed: it is read on a thread of its own, so a line printed during a task can be logged after the task ended (found by the masking test, which saw the secret)

## 3. The host (design decisions 2, 3 and 7)

- [x] 3.1 The host's environment holds only the allowlisted variables, never `FCON_*`
- [x] 3.2 A read end to end in a real host process: each block's records transformed, keyed by source key, shape-checked (invalid marked, not dropped), sent; the host waits for each answer; `end` done after the last block
- [x] 3.3 A package's `print` goes to standard error, never into the frames
- [x] 3.4 A contract the library doesn't support, a module that can't be imported, a dataset not declared: a lasting `end` naming it
- [x] 3.5 How a read ends: `Retry` passing with its wait; another exception passing; `Fail` and programming errors lasting with the traceback; all with secrets stripped
- [x] 3.6 `ack` with cancel: `ctx.cancelled` set, the read stops at the boundary, `end` cancelled; `stop`: the host ends without reading further
- [x] 3.7 `MemoryError`: a `crash` out of memory, and the host exits
- [x] 3.8 A block over the cap: a lasting `end` naming the block size setting

## 4. The `ctx` client

- [x] 4.1 Settings resolved in the host from the claim's project and environment values and the handed-over secrets; a resolving error is a lasting `end`
- [x] 4.2 Log lines reach the supervisor as frames, secrets stripped
- [x] 4.3 `ctx.lookup(name).get(key)` and `.get_many(keys)`: one round trip per batch, cached until the next block
- [x] 4.4 `ctx.http`: http and https only; each call's cost counted and reported with the next block; `Retry` (honouring `Retry-After`) for a timeout, a refused connection, 408, 425, 429 and 5xx; other answers returned

## 5. The supervisor's read session (design decisions 6 and 7)

- [x] 5.1 `Read.add_block` takes a fence called first in the block's transaction; a raise rolls the block back
- [x] 5.2 A read task through a real host into open versions: every block written with the cursor, the lease renewed in the same transaction, the ending `done` with the counts
- [x] 5.3 The second shape check and the key-unchanged check set a record aside with its reason; the rest of the block is written
- [x] 5.4 A cancel flag on the task: the next `ack` carries it and the session ends cancelled
- [x] 5.5 A lease lost between two blocks: the block is not written, the host is told `stop`, the session ends with lease lost
- [x] 5.5.1 (added) A source that reports deletes ends the read lasting: #35's reading cannot store them yet, and dropping them silently would lose them (noted on #53)
- [x] 5.6 Lookups answered through the `Lookups` interface; log lines stripped again and logged; a forged frame (unknown type, over the cap, undecodable) ends the task lasting and stops the host
- [x] 5.7 Crash kinds: `out_of_memory` from the host; `stopped`, `time_limit`, `signal` and `exited` from the exit; whether each was caused by the task
- [x] 5.8 The session's log line when it ends, never a secret or a claim token

## 6. Docs

- [x] 6.1 `docs/architecture.md`: the host and the supervisor, and what crosses between them
- [x] 6.2 Scope notes on #53: what #45, #36, #46 and build 6 take from here

## R1. Review round 1 (Sonnet, 4-Dec-2026)

- [x] R1.1 Level 1: a set-aside reason and a source key are masked on both sides (a transform's error held the secret)
- [x] R1.2 A block is refused for a column type no host writes, and for more than its decoded cap, batch by batch; an all-null field is written as text, never Arrow's null type
- [x] R1.3 A header with NaN, infinity or JSON nested past Python's limit, and JSON text that does not read back, are protocol breaks; a wait over a year is refused; calls count only as a whole number of 0 or more
- [x] R1.4 The host's output is read in bounded lines, masked before it is cut; one set-aside log line per block; a log frame's logger name masked; a lookup's answer over the block cap ends the task lasting
- [x] R1.5 The host starts in an empty folder of its own; a host that stops talking but runs on is killed when its end is awaited; the Threats section says what the environment does not cover

## R2. Review round 2 (adversarial, Sonnet; the owner's yes, 4-Dec-2026)

- [x] R2.1 Level 1 (raised on triage): every ending's reason is masked before `run_read` returns (a reason can quote a forged frame's type, outcome or wait); field names are masked like values
- [x] R2.2 `decode_block` refuses a hub-named column other than its two, a duplicate or null source key, values Python cannot hold (a date past 9999) and decimals that do not read back
- [x] R2.3 A key holding NUL is set aside; a read cursor holding NUL ends the read lasting (Postgres text cannot keep it)
- [x] R2.4 Any `OSError` talking to the host is a host gone (Windows gives errno 22, not a broken pipe); `close()` tolerates an input that will not close, and waits a bounded time for the host's output, whose reader closes it
- [x] R2.5 Not in code: one host per tenant (#45, noted on #53); killing a package's child processes with its host (#76)

## R3. Review round 3 (Sonnet, 4-Dec-2026; the last of three)

- [x] R3.1 A log line or a reason is cut to 8 KiB in the host, so a long one can't make its frame too large and kill the host; a block's deletes cross as a count
- [x] R3.2 A slice another read holds ends the task passing, with what it wrote, and the host is told to stop
- [x] R3.3 `ReadRequest` carries a slice's partition to the host
- [x] R3.4 The child-process test runs a task first, so the child really exists (it never did)
- [x] R3.5 Level 3 taken: the decoded cap follows the request's block cap; the session takes its request in its constructor; a description corrected
