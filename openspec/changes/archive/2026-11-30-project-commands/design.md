## Context

Issue 49 (rounds 1–6, later rounds win) agreed the SDK; this change is its build 3, the project
commands. Build 1 (issue 50) gave the declarations, `Settings.resolve` (which takes the layers as
values), `import_declarations` (with its `import-failed` error) and `write_catalog`; build 2
(issue 51) the in-memory engine and the test kit. Both left two things here: reading `fcon.toml`
and `fcon.local.toml` into the settings' layers, and the check's findings about a parent route
and personal fields. `fcon check --env` and the other server commands are issue 57; templates
are issue 59; the host's time limit on importing a package is issue 53. Packaging (area 2, D-06)
has no design yet, so `fcon build` does the least a package needs.

```mermaid
flowchart LR
  dev["developer, CI or agent"] --> cli["fcon new | check | run | test | build<br/>(--json)"]
  subgraph cli_pkg["fcon_cli.project"]
    cli --> layout["the project: fcon.toml, fcon.local.toml,<br/>pyproject.toml, src/&lt;module&gt;"]
    cli --> findings["findings and the report:<br/>text through the error helper, or JSON;<br/>exit 0 / 1 / 2"]
  end
  layout --> sdk["fcon_sdk: import_declarations,<br/>Settings.resolve, write_catalog"]
  cli --> engine["fcon_sdk.engine.MemoryEngine<br/>(fcon run)"]
  cli --> pytest["python -m pytest<br/>(fcon test)"]
  cli --> uv["uv build --wheel<br/>(fcon build)"]
```

## Goals / Non-Goals

**Goals:** `fcon new flow|connector`, `fcon check` offline, `fcon run`, `fcon test`, `fcon build`;
findings `{level, code, where, message, fix}`; `--json` with a stable, documented schema; exit
codes 0, 1 and 2; the import-failure finding; the `.gitignore` entry; the literal-secret check;
the project's settings files read into the layers.

**Non-Goals:** `--env` and the server commands (issue 57); templates (issue 59); a time limit on
importing the project (issue 53, the host); pinned dependencies, checksums and signing of a
package (D-06); `--json` for the existing operator commands (`db`, `users`, `catalog`,
`settings`, `data`), which issue 57 moves behind the API.

## Decisions

### 1. A project is a folder with `fcon.toml`; its name and version are `pyproject.toml`'s

A project is the folder holding `fcon.toml`, found from the current folder upwards (so a command
works from `tests/` too). The package's name and version are `[project] name` and `version` in
`pyproject.toml`, which building a wheel needs anyway; its code is `src/<module>`, the module the
name with `-` as `_` (`shop-flows` → `shop_flows`). `fcon new flow|connector` in a folder with no
`fcon.toml` makes the project first, named after the folder, or `--package` when the folder's
name cannot be a package's: `pyproject.toml` (the flow library as a dependency, the test kit for
development, pytest's `pythonpath = ["src"]` so the tests import the package without installing
it), `fcon.toml`, `conftest.py` turning the test kit's fixtures on (ADR 0026), `.gitignore`
(`fcon.local.toml`, `dist/`, caches) and the package's `__init__.py`.

- Rejected: a separate `fcon new project` — the design names only `flow` and `connector`, and it
  is one more step before anything runs.
- Rejected: the name and version in `fcon.toml` — a second copy of what `pyproject.toml` must
  hold for the build; two copies drift.

### 2. The settings files: `[settings.<name>]` by dataset or route, secrets only locally

`fcon.toml` (in git) holds `contract = 1`, the contract the package targets (issue 49 round 3),
and the project layer of each connector's settings, by the name of its dataset or route, the
same names `EngineSettings.values` uses:

```toml
contract = 1

[settings.orders-sync-destination]
batch_size = 200
```

`fcon.local.toml` (git-ignored, on the developer's machine) has the same `[settings.<name>]`
tables, which `fcon run` lays over the project's, and a `[secrets]` table of secret values by
secret name. A secret's value may also come from the environment variable
`FCON_SECRET_<NAME>` (the name upper-cased, `-` as `_`), which wins over the file (design point
4: "`fcon.local.toml` or environment variables"). The local file stands in for the environment's
layer; its values are TOML-typed, so they are passed as the project layer merged over
`fcon.toml`, keeping the engine as it is.

- Rejected: environment variables only — no place to keep a local run's settings; the design
  names the file.
- Rejected: a `[secrets]` table in `fcon.toml` — it is in git; the check refuses one (decision 5).

### 3. Declarations are read in the command's own process

`fcon check`, `run` and `build` put the project's `src` first on the import path, import the
package with `import_declarations`, and take the package's modules out of `sys.modules`
afterwards, so a second command in one process (a test) imports fresh code. A hung import hangs
the command; on a developer's own machine they see it and stop it.

- Rejected: a child process with a time limit and an output cap — that is the package host's job
  on the server (R2.17, issue 53), and here it would only add a second process to debug.

### 4. One report for every command: findings, `--json`, exit codes

Every project command builds a report: its findings, and what the command did (the flows it
found, the counts of a run, the tests' results, the files written). In text, each finding is
printed through the error helper (`fcon_cli.problems.Problem`, convention 2):
`error: dataset orders-sync-records: the dataset orders-sync-records has no key
[dataset-without-key].` and its fix on the next line. With `--json` the report is one JSON
object on stdout, its form documented in `docs/project-commands.md` and kept by later versions
(fields are only added):

```json
{"schema": 1, "command": "check", "ok": false, "exit_code": 1,
 "findings": [{"level": "error", "code": "dataset-without-key", "where": "dataset orders-sync-records",
               "message": "the dataset orders-sync-records has no key", "fix": "Name the field ..."}],
 "flows": ["orders-sync"]}
```

Levels are `error`, `warning` and `info`. Exit codes: 0 when no finding is an error, 1 when one
is, 2 when the command was used wrongly — a bad argument, no project here, a flow the project
does not have, a file `fcon new` would overwrite — reported as an error finding of its own code
(`usage`, `no-project`, `no-such-flow`, `exists`). An `fcon` bug keeps its exit code 1 and the
error helper's bug message with its traceback. A `FlowCodeError` becomes a finding as it is.

- Rejected: a separate machine format per command — every consumer (CI, agents) would parse
  each differently.
- Rejected: exit 2 for every problem, as the operator commands do — R1.5 needs warnings to pass
  and failing findings to differ from a command used wrongly.

### 5. What the offline check looks at

| Finding | Level |
|---|---|
| A mistake in a declaration, a module that cannot be imported (`import-failed`, naming what is missing), a name two declarations share (`FlowCodeError`'s code) | error |
| `fcon.toml` or `fcon.local.toml` that is not TOML, `pyproject.toml` without a name or version, a package name the catalog cannot take | error |
| The contract missing, or one this library does not support (`contract-not-supported`) | error |
| Settings for a name that is no dataset or route of the package; a setting the connector does not declare or of the wrong type (`Settings.resolve`'s codes) | error |
| A literal secret: a `[secrets]` table in `fcon.toml`, a value for a field that is a `Secret`, or an address with a password in it | error |
| One name used by two kinds (a flow and a dataset both `orders`): the catalog refuses it | error |
| A parent route the parent dataset's flows do not have; parents in a cycle | error |
| A personal field or the person key missing from a declared shape | error |
| A setting with no default and no project value: it needs one in each environment (`--env` checks it, issue 57) | warning |
| A dataset read by a change stamp (`Cursor`): it cannot see records deleted at the source | warning |
| Two flows sending the same dataset; personal fields without a person key; `fcon.local.toml` present but not git-ignored | warning |
| A destination that skips deletes or applies them as soft deletes | info |

An import failure stops the checks that need the declarations; the file checks still run, so
every problem the check can see is listed at once. A secret's value is never printed: a finding
names the setting or the secret, never its value.

- Rejected: stopping at the first error — R1.5 asks for one answer a program reads, and a
  developer fixing one problem per run is slow.

### 6. `fcon run` runs the flow's own connectors once, in a fresh engine

`fcon run <flow>` runs the flow with the connectors its code declares (a template's memory
connectors, or real ones against systems on the developer's machine) in a new `MemoryEngine`, so
every run is a first run. It prints the counts, and per route what was received, set aside and
held, and each delivery's state. A failed read or a failed delivery is an error finding (exit 1);
a record set aside or a hold is a warning. A setting or secret with no value is the engine's
`FlowCodeError`, an error before anything is read.

- Rejected: keeping the engine's state in a local file between runs — not in the design, and the
  test kit already shows a second run.

### 7. `fcon test` runs pytest in a child process

`fcon test [pytest arguments]` runs `python -m pytest` with the command's own Python, in the
project's folder, so the project's `pyproject.toml` configures it. In text its output goes
straight to the terminal; with `--json` the output goes to stderr and the report counts the tests
from pytest's JUnit XML, one error finding (`test-failed`) per failing test, named by its node
id. Exit 1 when a test fails or none is found; 2 for pytest's usage error; a missing pytest is a
finding saying to install `fcon-sdk[testing]`.

- Rejected: `pytest.main()` in the command's process — the project's modules and plugins would
  stay loaded in it, and a test's `sys.exit` would end the command.

### 8. `fcon build` checks, writes the catalog, then `uv build --wheel`

`fcon build` runs the check; with an error it builds nothing (exit 1). Otherwise it writes
`dist/<package>-<version>.catalog.json` with `write_catalog` (the file `fcon catalog record`
takes) and runs `uv build --wheel --out-dir dist` in the project's folder. A missing `uv`, or a
build that fails, is an error finding with uv's last lines.

- Rejected: writing the wheel ourselves — the build backend exists; a second one would drift.
- Rejected: the `build` package — a new dependency doing what uv, the project's own tool, does.

### 9. `fcon new` writes from templates in the CLI package, never over a file

The files `fcon new` writes are text templates inside `fcon_cli` (`string.Template`), filled
with the names: a flow `orders-sync` gets `src/<module>/orders_sync.py` (the dataset
`orders-sync-records` from a memory source of three sample records, sent to the memory
destination `orders-sync-destination`, both from the test kit, so it runs and passes on copy,
issue 49 point 8) and `tests/test_orders_sync.py`; a connector `crm` gets
`src/<module>/crm.py` (`CrmSettings`, `CrmSource` and `CrmDestination`, an in-memory example
of each) and `tests/test_crm.py` (the connector kit's three checks). A name is checked as a
catalog name, so it can't reach outside the project. A file that exists already is never
overwritten: the command stops before writing anything (exit 2).

- Rejected: copying a template folder — two names to fill in a handful of files; the templates of
  R1.7 (issue 59) bring their own folders.

## Threats

- **A developer commits a secret** in `fcon.toml`: the check fails on a `[secrets]` table, on a
  value for a `Secret` field, and on an address holding a password (tests in `test_check.py`);
  `fcon new` git-ignores `fcon.local.toml`, and the check warns when it is not ignored.
- **A secret reaches a log, CI output or an agent:** findings and reports carry names only; the
  literal-secret finding names the key, never its value (a test asserts the value is absent from
  the text and the JSON). A `Secret` prints masked (issue 50).
- **A name in `fcon new` leaves the project** (`../x`): names are catalog names, a-z, 0-9, `-`
  and `_` (a test).
- **The project's code runs on import:** it is the developer's own code on their own machine;
  the server imports packages only in its hosts (issue 53).

## Risks / Trade-offs

- [`uv build` needs `uv` and, the first time, the build backend from the index] → the finding
  says to install uv; CI has both.
- [This PR is larger than the soft limit of about 600 lines] → five commands with one report;
  each command is a file of its own under `fcon_cli.project`.

Nothing to undo: the change adds commands; no stored data, no server code.
