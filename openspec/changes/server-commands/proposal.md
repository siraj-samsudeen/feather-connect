## Why

A developer can write, check, run and test a flow on their own machine (issues 50 to 52), but
nothing on the command line reaches a server: they cannot see what runs there, retry a failed
task, check a project against what an environment already holds, or look at the data a dataset
has stored without a database password. R1.11 promises a read-only SQL query of a dataset's
stored data from the command line, with the same rights, personal fields masked and every query
audited. The packaging builds (issues 65, 67, 68 and 69) are blocked by this one: their
`publish`, `install`, `switch` and `promote` commands go through the API and tokens built here.

This change is build 7 of the SDK design (issue 49, points 1–8, review rounds 1–6), scoped by
the owner on 5-Dec-2026 (issue 57, answer A): the API tokens, the token-authenticated API and
the command plumbing, `fcon status`, `fcon runs`, `fcon retry`, `fcon check --env`, `--reason`
in protected environments, and all of `fcon query` over the tables that exist.

What people get: an administrator gives a developer, an operator, CI or an AI agent a token for
one environment, with a role and, when needed, the right to see personal data. With it, from
any machine, they see the environment's flows and runs, retry a failed task, check a project
against the environment, and query a dataset's versions, contents and current state in plain
SQL, read-only, with no database password and no way to see another tenant's data.

## What Changes

- **API tokens:** `fcon tokens add|list|revoke`, run by an administrator on the server's
  machine. A token has a name, a role, the personal-data grant or not, and an expiry; it is shown
  once and stored only as a hash. Every use is checked: unknown, expired or revoked tokens are
  refused the same way.
- **The API:** a JSON API under `/api/v1/` on the server, answered only to a valid token, every
  route checking the token's role through the one rights check; refusals are audited.
- **Environments on the command line:** a server command takes `--env <name>`; the address and
  token come from environment variables or the developer's local settings file, never
  from the project's shared files; a token is never sent over plain http except to the developer's own machine.
- **`fcon status`:** the environment's name, whether it is protected, its workers, and each
  flow's last run.
- **`fcon runs`:** the latest runs, of every flow or one, with their failed tasks.
- **`fcon retry`:** retries a failed task; in a protected environment it needs `--reason`,
  which goes on the audit record.
- **`fcon check --env`:** the offline check, plus what only the environment knows: a name
  another package there already declares, and a setting with no value in the code, the project
  or the environment.
- **`fcon query`:** one read-only SQL query over the environment's stored data. Each tenant has
  its own database login, with no membership of any other role, and its own schema of views of
  its datasets and versions with the tenant fixed in them; both are created at upgrade for every
  tenant, and the login's password is derived from the server's secret key and changed at every
  upgrade. The server opens one new connection per query as that login, decodes the datasets the
  query reads into temporary tables, masking personal fields unless the token has the grant,
  checks that the text parses as one select using only allowed tables, functions and casts,
  runs the query as rewritten from that checked form, runs it read-only with a time limit, returns at most a capped number of rows, and
  records the query in the audit log.
- Every server command answers as text or `--json`, with the exit codes of the project commands.

## Capabilities

### New Capabilities

- `server-commands`: tokens for an environment, and the commands that reach it: its status, its
  runs, retrying a task, checking a project against it, reasons in a protected environment.
- `data-queries`: querying a dataset's stored data in SQL from the command line: read-only,
  within the tenant, personal fields masked without the grant, limited and audited.

### Modified Capabilities

None. The offline `fcon check` keeps its promises; checking against an environment is a
server command's promise (`server-commands`).

## How we will know it is broken

- Every API refusal (bad token, not allowed, no reason) is logged with the request id and the
  token's id, never the token, and refusals of rights and reasons are audited.
- Every query is logged with the request id, the token's id, its row count, its duration and
  whether it was refused or timed out; its text goes on the audit record, never in the log.
- A query login the server cannot sign in with (an upgrade not run after a key change) is logged
  as an error: "query login refused for tenant …", with a runbook entry in `docs/runbook.md`.
- No new alert: the existing error-rate view covers the API's errors.

## Impact

- Code: `fcon_server.api` (new: tokens, the API router), `fcon_server.query` (new: logins,
  views, decoding, checking, running), the gate (the API's prefix), the server's settings
  (environment, protected), `fcon_cli` (`tokens`, the server commands, `check --env`, environment
  settings), `fcon db upgrade` (query logins and views for every tenant).
- Database: new tables for tokens, query logins and queries; a schema of views and a login role
  per tenant and database. Adds only (convention 15).
- Deployment: the upgrade step also needs `FCON_SECRET_KEY` (and `FCON_SECRET_KEY_PREVIOUS`);
  the owner user needs the right to create roles; `docs/deploy.md` says so.
- Dependencies: sqlglot (MIT, pure Python) in `fcon-server`, to parse and check a query (ADR
  0034). The command line calls the API with the standard library.
- Docs: `docs/server-commands.md` (new: commands, environments, JSON, exit codes, the query
  tables and functions), `docs/architecture.md`, `docs/deploy.md`, `docs/runbook.md`; ADRs 0032
  (API tokens and the API), 0033 (query logins and views) and 0034 (sqlglot), proposed.
- Not in this change (owner, 5-Dec-2026): `publish`, `install`, `switch` and `promote` (issues
  65, 67, 68, 69); `fcon holds`, the token's approver right and the query views of deliveries and
  cross-references (issue 36); making tokens on the dashboard.
