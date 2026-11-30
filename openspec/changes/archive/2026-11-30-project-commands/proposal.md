## Why

A developer can declare a flow (issue 50) and test it in memory (issue 51), but only by writing
the project's files, its test set-up and its scripts by hand, and nothing tells them what is
wrong with a project before the server does. R1.3 promises a command that starts a new flow or
connector with its code, settings and tests; R1.5 a command that checks a project without
running it and answers in a form a program can read, warnings not failing it; R1.10 that every
such error says what is wrong and how to fix it.

This change builds the project commands of the SDK design (issue 52, build 3 of issue 49, rounds
1–6): `fcon new flow|connector`, `fcon check`, `fcon run`, `fcon test` and `fcon build`, each
offline, each with `--json` and the same exit codes, so a developer, CI or an AI agent works the
same way.

What people get: one command makes a project whose tests and local run pass at once; one command
lists every problem at once, each with where it is and how to fix it; one command runs a flow on
their machine and prints what happened; one runs its tests; one builds the package with its
catalog; and an agent reads every answer as JSON with a stable schema.

## What Changes

- **`fcon new flow <name>` and `fcon new connector <name>`:** in a folder without a project,
  first make one (its package settings, its project settings file, the test set-up turning the
  test kit on, and a git-ignore entry for the local settings file); then add a flow, or a
  connector with its settings, each with tests that pass at once.
- **`fcon check`:** imports the package's declarations (never runs a flow, connects nowhere) and
  reports every finding: a declaration's mistake, a module that cannot be imported (naming what
  is missing), the contract the project states, the project's settings against each connector's
  declared settings, a secret's value written in the project's settings, a parent route that the
  parent dataset does not have, personal fields missing from the declared shape, and warnings
  such as a change-stamp read that cannot see hard deletes. `--env` waits for the server
  commands (issue 57).
- **`fcon run <flow>`:** runs the flow once in memory with its own connectors, the project's
  settings and the local settings file (with its secrets), and prints the counts, what each
  route received, what was set aside and what is held.
- **`fcon test`:** runs the project's tests with pytest and reports each failing test.
- **`fcon build`:** checks the project, then writes the package (a wheel) and its catalog file
  into `dist/`.
- **Findings, `--json` and exit codes:** a finding is `{level, code, where, message, fix}`; every
  project command takes `--json` and prints one JSON object with a stable, documented schema;
  exit code 0 when fine (warnings included), 1 for failing findings, 2 for a usage error. Text
  output goes through the error helper (convention 2).
- Reading `fcon.toml` and `fcon.local.toml` into the settings' layers, which issues 50 and 51
  left to this change.

## Capabilities

### New Capabilities

- `project-commands`: starting a flow or a connector, checking a project, running a flow and its
  tests on the developer's machine, building the package, and answers a program can read.

### Modified Capabilities

None. The flow library's declarations, settings and test kit keep their promises; these
commands use them.

## How we will know it is broken

Nothing to watch in production: the commands run on a developer's machine or in CI, offline, and
never reach the server or its database. A broken command shows as a failing acceptance scenario
or inner test in CI; a bug in a command prints the error helper's bug message with its traceback
and exits 1.

## Impact

- Code: `fcon_cli.project` (new), `fcon_cli.main` (the new commands). The flow library is used
  as it is; it still imports neither the server nor the command line (convention 6).
- Dependencies: none new. `fcon build` calls `uv build`, the project's own tool (AGENTS.md).
- Docs: the CLI's JSON schema and exit codes (`docs/project-commands.md`), the SDK's README
  (starting a project), `docs/architecture.md` (the project commands), CONTRIBUTING if it
  mentions writing a project by hand; ADR 0027 (the project's files and the commands' answers).
- Not in this change: the checks R1.5 names for things not built yet (budgets, issue 46;
  derived datasets and readiness waits, issues 55 and 37) and names shared with other packages
  (`--env`); `fcon check --env` and the server commands (issue 57); templates (issue
  59); the host's time limit on importing a package (issue 53); packaging beyond a wheel and its
  catalog (pinned dependencies, checksums, signing: the packaging design, D-06).
