## Why

A flow is meant to be plain Python (R1.1), yet the flow library is empty: a developer has no
way to declare a dataset, a flow or its routes, and the product's catalog can only be fed a
hand-written definitions file. Every later SDK build — the in-memory engine and test kit (#51),
the project commands (#52), the host and supervisor (build 4) — needs one agreed contract and
one shared set of rules first, so that the engine on a laptop and the engine on the server can
never disagree about what changed, where a record belongs, or which key a destination sees.
This change builds that contract and that core (issue 50, part of the SDK design agreed in
issue 49, rounds 1–6, and issue 31's amendments).

What people get: a developer writes a flow in Python with a few declarations and gets a catalog
of it, with each connector's settings described, that the product records as it is; settings
come in three layers and say which layer set each value; every mistake in the code says what is
wrong and how to fix it; records are checked against a declared shape.

## What Changes

- **Declarations** (`fcon_sdk`): `Dataset`, `Flow`, `Route` with `ParentRoute`; how change is
  found (`Cursor`, `Full`, `Events`); how a dataset is split (`ByDay`, `ByMonth`, `ByValue`,
  `ByKeyHash`); `@dataset.transform` and `@route.transform` to attach transforms. Plain data,
  checked when they are made: a mistake raises an error that says what is wrong and the fix.
- **Connector base classes:** `Source` (`read`, and optionally `partitions`, `fetch`,
  `list_all`) and `Destination` (`write` or `write_each`, `find`, and how it is repeat-safe).
- **The types that cross the contract:** `Block`, `Deleted`, `Skip`, `Position`, `Partition`,
  `SourceChange`, `Change`, `ChangeBlock`, `Outcome`, `Outcomes`, and the `Retry` and `Fail`
  errors.
- **Settings and secrets:** a connector's `Settings` class (typed fields with defaults), its
  values resolved from the code, the project and the environment, each with the layer that set
  it; `Secret` is a name, printed masked, never read at import.
- **Reading declarations and writing the catalog:** importing a flow's modules collects what they
  declare; the catalog is written as the definitions file `fcon catalog record` already reads,
  with each connector's settings described as a JSON schema.
- **The SDK contract version:** a package says the contract it targets; one the library does
  not support is refused with its own error code.
- **The shared core** (`fcon_sdk.core`, the design's `fcon_core`): fingerprints, the shape check,
  routing a record to its partition, idempotency keys and `change_id`, order, the comparison of
  a key's split pieces, the `maybe_sent` rule and the order of `find()` calls. The server's own
  fingerprint and slice rules (issue 35) move into it, so the server and the in-memory engine
  run the same code.
- ADR 0025: the shared core lives in the flow library, and the server depends on the flow library.

## Capabilities

### New Capabilities

- `flow-library`: a flow written in Python, its catalog written from the code with its settings
  described, layered settings with the layer that set each value, errors that say how to fix
  the code, the shape check, and the contract a package targets.

### Modified Capabilities

None. The stored-data rules that move into the shared core keep their behaviour.

## How we will know it is broken

Nothing to watch yet: the library runs inside a developer's process and, later, the package host;
it logs nothing and runs nowhere on its own. Its errors are values the project commands (#52)
turn into findings. The move of the fingerprint and slice rules is covered by the existing
stored-data scenarios and inner tests, unchanged.

## Impact

- Code: `fcon_sdk` (new: declarations, connectors, contract types, settings, catalog writing,
  the core); `fcon_server.data` (fingerprints and slice rules now imported from the core).
- Dependencies: `fcon-server` depends on the workspace's `fcon-sdk` (ADR 0025); no outside
  package is added. The flow library still imports neither the server nor the command line.
- Docs: `adr/0025`, `docs/architecture.md` (the shared core), the SDK's README.
- Not in this change: running reads, transforms and deliveries (the in-memory engine, #51);
  `fcon check`, `fcon run`, `fcon.toml` and `fcon.local.toml` files (#52); Arrow tables in
  blocks and the host boundary (build 4); table and SQL transforms and lookups (build 6);
  readiness sets (`ready_when`, #37); webhook verification (build 8).
