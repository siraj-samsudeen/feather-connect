# 0031. Package code runs in a host process per package version, spoken to over pipes

- Status: proposed
- Date: 2026-12-04
- Decision-makers: the project owner (to decide on the PR)
- Decided in: issue #42, point 6 and review rounds 1 and 3; built in issue #45

## Context and Problem Statement

A worker runs package code: a flow's connectors and transforms, written by whoever wrote the
package. That code must never reach the product's database, its secrets or another package
(R2.17, convention 16); a hung or crashing package must be stopped without touching others
(R6.13); and two versions of one package must run side by side, so a run finishes on its own code
(R2.19). The supervisor, which holds the database address, has to hand work to that code and take
its results back.

## Considered Options

- A host process per package version, started with an environment built from an allow-list, spoken
  to in JSON lines over its standard input and output.
- `multiprocessing` with pickled messages.
- A host per version listening on a local socket (HTTP or gRPC).
- Every package loaded in the worker's own process.

## Decision Outcome

Chosen option: "a host process per package version, JSON lines over its standard input and
output", because the supervisor then never runs anything the package sent (JSON is data; pickle is
code), no port is opened, and killing the process stops the package whatever it is doing. The
host's environment holds only what the operating system needs to start Python and the package
folder on its import path: no `FCON_*` setting, no database address, no secret key. Values JSON
lacks carry a type tag. A line over a size limit, or not a known message, ends the host as
crashed.

A version's hosts are a pool of single-task hosts: a host serves one task at a time (the protocol
carries no task id), then waits idle for the next task of its version, so a task rarely pays
seconds to start one; a worker has at most its tasks at once hosts, and one that crashed or was
killed is never reused. A host that can't load its package's code exits with code 3, so failing
to start is told from a crash without a new message (engine-workers, design decision 3).

### Consequences

- Good, because a package's crash or hang is one process to kill, counted against the task it was
  running only.
- Good, because the protocol is small enough to read in one module, and testable with a fake
  package.
- Bad, because records cross a pipe as text: slower than shared memory, and a block's size is
  capped by the line limit.
- Bad, because until packages get environments of their own (D-06) the host shares the worker's
  libraries and runs as the same operating-system user, so it can read that user's files. D-06 and
  the deployment guide close this.
