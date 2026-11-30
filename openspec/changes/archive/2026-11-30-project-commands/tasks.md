## 1. First-time setup — `acceptance-tests/` exists (issue 4); only what this change adds

- [x] 1.1 A page object for a developer's project: makes an empty folder of the scenario's own, runs `fcon` commands in it with the workspace's Python (`uv run --project <repo> fcon ...`), edits the generated code the way a scenario says (a key left out, a missing import, a change stamp, a refusing destination, a destination needing a secret, a failing test), writes the settings files, and keeps each command's exit code, output and JSON; the texts the steps rely on live in it

## 2. Step definitions — one task per pending step group; each = fails for the right reason → implement → passes → commit

### Starting a project

- [x] 2.1 project-commands: Given an empty folder named "shop-flows"; When the developer starts the flow "orders-sync" in it; Given the developer has started the flow … (kept in git; its destination refusing record 2 …; needing the secret "crm_token") — red → green → commit
- [x] 2.2 project-commands: Then the project's tests pass (the connector kit's checks of "crm" among them); When the developer starts the connector "crm" — red → green → commit
- [x] 2.3 project-commands: When the developer writes a secret's value into the local settings file; Then git ignores the local settings file — red → green → commit

### Checking

- [x] 2.4 project-commands: When the developer checks the project; Then the check passes with no finding; And it lists the flow "orders-sync" — red → green → commit
- [x] 2.5 project-commands: the flow imports a module not installed; the contract no longer stated; Then the check fails, saying …; with 2 errors — red → green → commit
- [x] 2.6 project-commands: the project's settings hold a secret's value; Then … never goes in the project's settings; the answer does not show the value — red → green → commit
- [x] 2.7 project-commands: the dataset finds its changes by "updated_at"; Then the check passes with 1 warning; it warns … — red → green → commit
- [x] 2.8 project-commands: the key left out; When a program checks the project; Then the answer lists one finding …; the exit code says … (failing, fine) — red → green → commit

### Running, testing, building

- [x] 2.9 project-commands: When the developer runs the flow; Then the run reads 3 sample records, all 3 new; its destination receives all 3 (2 of the 3); the run shows record 2 set aside — red → green → commit
- [x] 2.10 project-commands: the local settings give "crm_token" a value; Then the run fails, saying the secret has no value; to set it in the local settings file — red → green → commit
- [x] 2.11 project-commands: When a program runs the flow "returns-sync"; Then the answer says the project has no flow …; the exit code says the command was used wrongly — red → green → commit
- [x] 2.12 project-commands: a failing test "test_orders_have_a_total"; When a program runs the project's tests; Then the answer says 1 test failed … — red → green → commit
- [x] 2.13 project-commands: When the developer builds the package; Then the package "shop-flows 0.1.0" is built; its catalog lists the flow; Then nothing is built; the check's finding is shown — red → green → commit

## 3. What no scenario drives — each arrives with the inner test that needs it

- [x] 3.1 The report: findings from `FlowCodeError`, levels, text through the error helper, the JSON form, exit codes 0/1/2, usage errors (argparse included) as findings under `--json`
- [x] 3.2 The project: found upwards from the current folder; `pyproject.toml` name and version; `fcon.toml` and `fcon.local.toml` read (not TOML, wrong types); secrets from `[secrets]` and `FCON_SECRET_<NAME>`; the package imported fresh each time
- [x] 3.3 The check's other findings: unknown setting, wrong type, setting without value (warning), settings for an unknown name, a `Secret` field given a value, an address with a password, one name used by two kinds, a parent route the parent does not have and a cycle of parents, personal fields and the person key against the shape, personal without a person key, two flows sharing a dataset, `fcon.local.toml` not git-ignored, deletes skipped or soft, the package name, the contract unsupported
- [x] 3.4 `fcon new`: the project named after the folder or `--package`, a bad name, a file that exists, a flow and a connector added to an existing project
- [x] 3.5 `fcon run`: read failure, failed delivery, holds; `fcon test`: no tests, pytest missing, pytest's usage error; `fcon build`: uv missing, a failing build
- [x] 3.6 Docs: `docs/project-commands.md` (the commands, the JSON form, exit codes), the SDK's README (starting a project), `docs/architecture.md`, ADR 0027
