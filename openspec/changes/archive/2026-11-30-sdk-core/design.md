## Context

Issue 49 (rounds 1–6, later rounds win) agreed the SDK's contract: round 3's interfaces as
amended by rounds 4–6, its ownership table and build order. Issue 31's "Amendments from the SDK
design" add the map of split pieces by `change_id`. This change is build 1: the contract and the
shared core. Nothing here runs a read or a delivery; #51's in-memory engine and build 4's
supervisor do, both on top of this core.

Issue 35 already built fingerprints and slice rules inside `fcon_server.data` for sealing. The
design says they belong to one shared core used by the supervisor and the in-memory engine alike,
"so they can't drift".

```mermaid
flowchart LR
  subgraph pkg["A team's package (flow code)"]
    flows["flows.py: Dataset, Flow, Route,<br/>its Source and Destination classes"]
  end
  subgraph sdk["fcon-sdk"]
    decl["declarations, connectors,<br/>contract types, settings"]
    cat["reading declarations,<br/>writing the catalog"]
    core["fcon_sdk.core (fcon_core):<br/>fingerprints, shape, partitions,<br/>keys, order, pieces, find order"]
  end
  subgraph server["fcon-server"]
    data["data: reading, sealing"]
    rec["catalog: recording"]
  end
  flows --> decl
  cat --> decl
  decl --> core
  data --> core
  cat -- "definitions file (JSON)" --> rec
  engine["#51 in-memory engine"] -. later .-> core
```

## Goals / Non-Goals

**Goals:** the declaration classes, the connector base classes and the contract's types as round
3–6 spell them; `Settings` and `Secret`; reading a package's declarations by importing it;
writing the catalog file `fcon catalog record` reads; the contract version; the shared core.

**Non-Goals:** running reads, transforms, deliveries or `find()` against a real store (#51, build
4); `fcon check`, `fcon run`, reading `fcon.toml` and `fcon.local.toml` (#52); Arrow tables in a
block (build 4); table and SQL route transforms, lookups (build 6); readiness sets (`ready_when`,
#37); webhook verification (build 8).

## Decisions

### 1. The shared core is `fcon_sdk.core`, and the server imports it

`fcon_core` of the design is the subpackage `fcon_sdk.core`. It holds only pure rules over plain
values and imports nothing of the rest of the SDK except the contract's types. `fcon-server`
depends on the workspace's `fcon-sdk`, and the fingerprint and slice rules issue 35 wrote in
`fcon_server.data` move into the core unchanged (their tests move with them); the server keeps
what touches the database (`ensure_partition`) and the `fcon data` command's text parsing.
ADR 0025 records it.

- Rejected: a fourth workspace package `fcon-core` — ADR 0002's three packages, a fourth
  `pyproject.toml`, and the flow library would depend on it anyway, so every package environment
  holds both.
- Rejected: leaving the server's copy and writing a second one in the SDK — exactly the drift the
  design forbids; the contract suite (build 5) would find it only after the fact.

### 2. The catalog is the definitions file the server already reads

The SDK writes `package`, `version`, `flows`, `datasets` and `routes`, each item named
`<package>.<local name>`. What the code decides goes in the item as data the recording keeps
whole: the source or destination (its class, its plain attributes, and its `settings_schema`),
key, partition fields, change, shape, write mode, parent. The code's values of operator settings
go under `settings`: a flow's `schedule`, and a cursor's overlap as the dataset's `look-back`.
The connector's settings schema is per dataset (its source) and per route (its destination),
because operators set connector values per stable name. `fcon catalog record` takes the SDK's
file as it is, which the acceptance scenario proves.

- Rejected: new top-level keys (`contract`, one package-wide `settings_schema`) — the reader
  refuses unknown keys, the package version's row has nowhere to keep them, and nothing reads
  them yet.

### 3. A route's catalog name is unique in the package

A route's name defaults to its destination's name and is its local name in the catalog
(`shop-flows.crm`). Two routes of one flow with the same name are refused when the flow is
declared; two of one package, when its declarations are read. Each refusal says to give one a
`name=`.

- Rejected: names qualified by the flow by default (`orders-sync-crm`) — renaming a flow would
  then rename every route and lose its history unless each said `renamed_from`.

### 4. Settings: typed class fields read by the SDK itself; their schema is JSON Schema

A `Settings` subclass declares fields with annotations and defaults: `str`, `int`, `float`,
`bool`, a `Literal` of texts or numbers, `Secret`, or any of those `| None`. The SDK reads them
with `typing.get_type_hints`, resolves values from three layers (code default, project,
environment) keeping the layer that set each, and converts an environment's text to the field's
type. Its schema is a JSON Schema subset (`type`, `enum`, `default`, `required`), with a secret
written as `{"type": "string", "writeOnly": true, "x-fcon-secret": <name>}`; a standard the server
and agents can read without our code. A project layer that gives a secret a value is refused:
secrets come only from the environment (#49 point 4).

- Rejected: pydantic — a large dependency in every package environment (R2.11) and an ADR, for
  seven types; plain dataclasses — no conversion from text, no schema.

### 5. Every mistake is one error type with a finding's fields

`FlowCodeError` carries `code`, `where`, `message` and `fix`, the fields of #49 point 7's
finding (`level` aside), so #52 prints it unchanged. Declarations raise it when they are made
(at import); settings when they are resolved; reading declarations raises it with code
`import-failed`, naming the missing module, when a module cannot be imported.

- Rejected: collecting every mistake into a list before raising — the first mistake stops the
  import anyway, so later ones cannot be seen; `fcon check` (#52) collects across modules.

### 6. Keys and identities are text with fixed spellings

- A dataset's key is one field; a record's key is that field's value as text, as record state
  keeps it (issue 35). Composite keys are not in the agreed design.
- `change_id` is `<key>#<split index>`, read back by its last `#`, so a key holding `#` is still
  unambiguous.
- A block key is `<delivery id>:<block number>`; an idempotency key is the SHA-256 (hex) of the
  canonical JSON of `[block key, change_id]` (round 4, fix 5), 64 characters, within the limits
  of common APIs.
- `Position` and `Partition` values are JSON values of at most 16 KiB in canonical spelling (the
  size cap "set in the build", round 1, level 3).

### 7. The contract version is a number the library checks

`CONTRACT = 1`, `SUPPORTED_CONTRACTS = (1,)`. `check_contract(stated)` raises `FlowCodeError`
with code `contract-not-supported`, naming both. Where a package states it (`fcon.toml`) is #52's;
the host's refusal at load is build 4's; both call this.

## Risks / Trade-offs

- [The server now installs the flow library] → it is small and pure Python, with no dependency of
  its own; the import rule test still proves the library never imports the server.
- [Moving issue 35's rules] → a move, not a rewrite: the functions keep their bodies and tests, in
  their own `refactor:` commit with the same pass count.
- [`Block` takes only lists of mappings now] → Arrow tables arrive with the host boundary (build 4)
  as a second accepted form; the contract's version does not change for an added form.

## Migration Plan

Nothing to migrate: no table, setting or stored format changes. Undo is reverting the PR.

## Open Questions

None; the design answered every product question this build met.
