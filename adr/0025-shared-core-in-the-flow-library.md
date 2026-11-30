# 0025. The shared core lives in the flow library; the server imports it

- Status: accepted
- Date: 2026-11-29
- Decision-makers: the project owner
- Decided in: issue #50's build (the SDK design, issue #49 round 3: "one shared core library, `fcon_core`")

## Context and Problem Statement

Issue 49 agreed one shared core, `fcon_core`: fingerprints, the shape check, routing records to
partitions, idempotency keys, order, the comparison of split pieces, the `maybe_sent` rule and the
order of `find()` calls. The supervisor (in `fcon-server`) and the in-memory engine (in
`fcon-sdk`) must both run it, so they can never disagree. Issue 35 had already written the
fingerprint and slice rules inside the server. ADR 0002 sets three packages and forbids the flow
library from importing the server or the command line. Where does the core live?

## Considered Options

- A subpackage of the flow library, `fcon_sdk.core`; `fcon-server` depends on `fcon-sdk`.
- A fourth workspace package, `fcon-core`, that both depend on.
- A copy in each package, kept equal by the contract suite.

## Decision Outcome

Chosen option: "a subpackage of the flow library", because every package environment needs the
core anyway (the in-memory engine and the host run it), the dependency points the way ADR 0002
allows (the server may import the library, never the reverse), and it keeps three packages. The
server's fingerprint and slice rules move into it; the server keeps only what touches the
database or reads a command's text.

### Consequences

- Good, because one function decides a fingerprint, a slice and an idempotency key everywhere.
- Good, because the import rule test still proves the flow library imports neither the server nor
  the command line.
- Bad, because the server's environment installs the flow library: small, pure Python, with no
  dependency of its own.
- The core imports nothing of the SDK but its contract types, so it stays a set of pure rules.
