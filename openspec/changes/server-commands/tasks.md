## 1. First-time setup — `acceptance-tests/` exists; only what this change adds

- [ ] 1.1 A page object for an environment: starts the server of the scenario's own (its database, `FCON_ENVIRONMENT`, `FCON_PROTECTED`, `FCON_QUERY_ROW_CAP`, `FCON_QUERY_TIME_LIMIT`), runs `fcon tokens add|revoke` on it, sets `FCON_ENV_<NAME>_URL` and `_TOKEN` for the user's commands, runs the server commands with `--json` and keeps exit code, output and JSON, reads the audit log; the texts the steps rely on live in it
- [ ] 1.2 Helpers for the scenarios' data: a flow whose last run failed in its read task (through the engine's functions, as the scheduler doesn't exist yet), a dataset holding given orders with an optional personal field and a second read changing one, another tenant with its own dataset, another package declaring a name, an operator's setting value
- [ ] 1.3 The migration that only adds `fcon.api_token`, `fcon.query_login` and `fcon.query_run` (design decisions 1, 7 and 12), arriving with the first test that needs it (part 1: `fcon.api_token`, its own migration; `query_login` and `query_run` come with part 2)

## 2. Step definitions — one task per pending step group; each = fails for the right reason → implement → passes → commit

### Tokens

- [ ] 2.1 server-commands: an administrator has made the token "ci" with the developer role on "staging"; When the user asks for the status of "staging" with that token; Then the answer names the environment "staging" (and a program reads it, with its exit code) — red → green → commit
- [ ] 2.2 server-commands: the administrator has revoked the token "ci"; made it to last 1 day, 2 days ago; Then the command fails, saying the token is not valid …; to ask an administrator …; the audit log records the revocation — red → green → commit
- [ ] 2.3 server-commands: the environment "staging" is set to a plain http address on another machine; Then … the address must start with https; the server receives nothing — red → green → commit

### Status, runs and retry

- [ ] 2.4 server-commands: the flow "shop-flows.orders-sync" on "staging" whose last run failed (in its read task); Then the status shows it failed; the runs list shows the failed run first, with its failed read task — red → green → commit
- [ ] 2.5 server-commands: the user has an operator's (viewer's) token; When the user retries the failed read task; Then the task is queued to run again; or fails, saying retrying needs an operator, and the audit log records the refusal — red → green → commit
- [ ] 2.6 server-commands: the protected environment "production"; retries without a reason, or giving the reason …; Then it fails, saying "production" needs a reason …; or the audit log records the retry with the reason — red → green → commit

### Checking against an environment

- [ ] 2.7 server-commands: the package "returns-flows" on "staging" declares the dataset "shop-flows.orders"; When the developer checks the project against "staging"; Then the check fails, saying … already declared by "returns-flows" — red → green → commit
- [ ] 2.8 server-commands: its connector needs the setting "region" …; an operator has set "region" to "eu" on "staging"; Then the check passes with no finding; or fails, saying "region" has no value on "staging" — red → green → commit

### Queries

- [ ] 2.9 data-queries: the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3; the user has a developer's token; When the user queries "staging" counting the orders; Then the answer is one row: 3 — red → green → commit
- [ ] 2.10 data-queries: a second read changed the total of order 2; the changes of the second version; the versions with their counts — red → green → commit
- [ ] 2.11 data-queries: "email" a personal field; with and without the right to see personal data; Then the email shows masked, or shows — red → green → commit
- [ ] 2.12 data-queries: deleting the orders; calling the function that changes the database's settings; reading the database's own list of users; Then the command fails, saying … — red → green → commit
- [ ] 2.13 data-queries: another tenant on "staging" has the dataset with 5 orders; Then the answer is one row: 3 — red → green → commit
- [ ] 2.14 data-queries: the row cap is 5 rows; the time limit is 1 second, 30 orders; Then the answer shows 5 rows, cut; or fails, saying the query ran longer than 1 second — red → green → commit
- [ ] 2.15 server-commands and data-queries: an operator's token cannot query (refusal audited); the audit log records the query counting the orders, run by the token "ci" — red → green → commit

## 3. What no scenario drives — each arrives with the inner test that needs it

- [x] 3.1 Tokens (decision 1): the token's form and SHA-256, unique name per tenant, roles, expiry bounds, revoke, `fcon tokens list` never showing a token; made and revoked through the store (audited)
- [x] 3.2 The API (decision 2): the gate's `/api/` prefix, the router's token check on every route (a test calls each route without a token), the same 401 for unknown, revoked and expired, the JSON error form and status codes, the 1 MB body limit, a foreign Origin still refused
- [ ] 3.3 The server's settings: `FCON_PROTECTED`, `FCON_QUERY_ROW_CAP`, `FCON_QUERY_TIME_LIMIT` with their bounds and problems (part 1: `FCON_PROTECTED` done)
- [x] 3.4 The command line (decision 4): `--env` names, addresses and tokens from the environment and `fcon.local.toml`, `[environments]` in `fcon.toml` refused, no redirect followed, https except to the same machine, answers as text and `--json`, exit codes, unreachable server, timeouts
- [x] 3.5 Status, runs, retry and check services (decisions 5 and 6): rights per action, reasons in protected environments, 409 on a changed task, a task that is not failed
- [ ] 3.6 Query logins (decision 7): `fcon db upgrade` makes each tenant's login, schema and views, sets a new salt and a SCRAM verifier each time, warns without `FCON_SECRET_KEY`; role names per database; logins dropped with their database (`worktree_env.py --drop`, the tests' throwaway databases); the previous key tried; 503 when the login is refused
- [ ] 3.7 Decoding (decision 9): datasets named in the text, current records and changes, masking of personal fields and a personal key, the decode cap, the rollback
- [ ] 3.8 Checking the query (decision 10): sqlglot added (ADR 0034); one parsed select, the node-kind, function, cast and table allowlists, the regenerated text parsed again to the same tree and run with one statement only, read-only, the time limit, the row and size caps, the server-wide cap, Postgres errors reduced
- [ ] 3.9 Contract tests (decision 13), against a real database as the tenant's login
- [ ] 3.10 Recording (decision 12) and the log lines; the runbook entry for a refused query login
- [ ] 3.11 Docs: `docs/server-commands.md`, `docs/architecture.md`, `docs/deploy.md` (the owner's `CREATEROLE`, the upgrade's secret key, `deploy/compose.yaml`'s migrate service), `docs/runbook.md`; ADRs 0032, 0033 and 0034, proposed
- [ ] 3.12 `openspec validate server-commands --type change --strict`, and every end-of-change check (ruff, pyright strict, vulture, deptry per package, pytest with 100% coverage, the acceptance suite)
