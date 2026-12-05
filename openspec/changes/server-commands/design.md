## Context

The contract is issue 49 (points 1–8, review rounds 1–6; later rounds win), with the data
model's query interface (issue 31, round 3 amendments), scoped by the owner on 5-Dec-2026
(issue 57, answer A). On `main` today: the store and its audit log (ADR 0014), users and the one
rights check (ADR 0016), the catalog and operator settings (ADR 0019), stored versions and
record state (ADRs 0020–0023), the engine's runs, tasks and operator actions (ADR 0028), and
workers. There is no JSON API, no token and no query role yet.

```mermaid
flowchart LR
  dev["Developer, CI or agent<br/>fcon status / runs / retry / check --env / query"]
  admin["Administrator on the server's machine<br/>fcon tokens add / list / revoke"]
  subgraph server["fcon server"]
    gate["Gate<br/>/api/ open to the API's own check"]
    api["API router /api/v1<br/>token → caller → rights.require"]
    svc["Services<br/>status, runs, retry, check, query"]
  end
  subgraph pg["Postgres"]
    app[("fcon schema<br/>as the app role")]
    views[("fcon_q_&lt;tenant&gt; views<br/>tenant fixed")]
    login["login fcon_q_&lt;db&gt;_&lt;tenant&gt;<br/>no memberships, TEMP"]
  end
  upgrade["fcon db upgrade<br/>as the owner"]
  dev -- "https, Bearer token" --> gate --> api --> svc
  svc -- "pool, scoped to the tenant" --> app
  svc -- "one new connection per query" --> login --> views
  admin --> app
  upgrade -- "creates logins, schemas, views; new salt" --> login
  upgrade --> views
```

## Goals / Non-Goals

**Goals:** API tokens; the token-authenticated API and the command plumbing the packaging builds
reuse; `fcon status`, `runs`, `retry`, `check --env`; `--reason` in protected environments;
`fcon query` with per-tenant logins and views, decoding with masking, the parsed single query,
read-only, limits and audit; contract tests that a query cannot leave its tenant or read another
query's tables.

**Non-Goals (owner, 5-Dec-2026):** `publish`, `install`, `switch`, `promote` (issues 65–69);
`fcon holds`, the approver right, views of deliveries and cross-references (issue 36); tokens
on the dashboard; per-package token limits.

## Decisions

### 1. A token is its own row, made by an administrator on the server's machine

`fcon tokens add <name> --role viewer|operator|developer [--personal-data] [--expires-in-days N]`
(default 90, at most 365), `fcon tokens list`, `fcon tokens revoke <name>`, run like `fcon
users`, as `system:fcon-tokens`, on the database the settings name. No token carries the
administrator's role: administration stays on the server's machine. The token is `fcon_` and 43
URL-safe characters (32 random bytes), printed once; the table `fcon.api_token` keeps its
SHA-256 (a secret column, indexed), its name (unique per tenant), role, personal-data grant,
expiry and revocation time. The lookup is scoped to the request's tenant like every query (in M1
`default`, from `request_tenant()`), never read across tenants. A request's actor is
`token:<id>`; its role and grant are read fresh from the row on each request. A token lives in
one server's database, so it works only in its environment.

- Rejected: a token owned by a user, its rights capped by the user's (CI and agents have no
  user; two rules to read on every request). Argon2 for the hash: a 256-bit random token can't
  be guessed, and a slow hash on every API call only costs.
- Rejected: tokens that never expire (a forgotten token in an old CI secret stays valid);
  administrator tokens (no API action needs one).

### 2. One JSON API under `/api/v1/`, closed by the router's own check

The gate opens the prefix `/api/` (no session, no sign-in redirect; a change from another site's
Origin is still refused); the path is matched exactly as Starlette routes it, and tests try
`/API/`, `//api/` and `/api/../`. The API router carries one dependency on every route: it reads
`Authorization: Bearer <token>`, finds the live row by hash, and gives a `Caller` with the
token's role, plus the grant. Unknown, revoked and expired tokens get the same 401, logged with
the request id (not audited: no caller is known). Each route then calls its service, which calls
`rights.require` (refusals audited, 403). Answers are JSON; errors are `{"error": {"code",
"message", "fix"}}` with 401, 403, 404, 409 (changed by someone else), 413 (body over 1 MB), 422
(needs a reason, or a refused query), 429 (too many queries at once) and 503 (database or query
login unavailable). No OpenAPI or docs routes (already off), no CORS headers, no cookies read, so
no form token. A test lists every route under `/api/` and calls each without a token.

- Rejected: the dashboard's session cookie from the command line (a sign-in flow in a terminal,
  and forged requests to defend against); a separate API process (a second thing to deploy).

### 3. Services shared with the pages to come

Each command is a function in `fcon_server` taking the store, the `Caller` and plain values, and
giving dataclasses: `api/status.py`, `api/runs.py` (with retry), `api/check.py`, and
`query/`. The routes only turn JSON into calls and dataclasses into JSON, so a page can call the
same service (AGENTS.md § Front end).

### 4. Environments on the command line: names, addresses and tokens, all local

`--env <name>` (letters, digits, `-`, `_`). The address is `FCON_ENV_<NAME>_URL`, else
`[environments.<name>] url` in `fcon.local.toml`; the token is `FCON_ENV_<NAME>_TOKEN`, else
`[environments.<name>] token` in `fcon.local.toml`. Neither comes from `fcon.toml`: a checked-in
address paired with a developer's own token could send that token to a host a cloned repository
names. An `[environments]` table in `fcon.toml` is refused, naming `fcon.local.toml`. An address
must be `https://`, except to `localhost`, `127.0.0.1` or `::1`; anything else is refused before a
byte is sent. The command line calls the API with the standard library (`urllib`), follows no
redirect (a redirect would carry the token elsewhere), and waits at most the query time limit
plus 30 seconds.

Answers: text through the error helper, or `--json` (one object, documented in
`docs/server-commands.md`). Exit codes as the project commands: 0 fine, 1 failing findings
(`check --env`), 2 a problem a person fixes (no address or token, unreachable, token refused,
not allowed, a refused query).

- Rejected: addresses in `fcon.toml` shared by the team (the token-to-a-stranger risk above); a
  configuration file in the home folder (one more file and format, ADR 0027).

### 5. Protected environments: the server reads `FCON_PROTECTED`

The server's settings gain `protected` (FCON_PROTECTED, as the operator commands read it). A
change through the API in a protected environment needs a non-blank `reason` (at most 500
characters) in its JSON body; without one it is refused with 422 `needs-a-reason` and a refused
audit record. The reason goes into the request's context, so the change's audit record keeps it.
Only `retry` changes anything in this change; the packaging commands reuse the same rule.

### 6. Status, runs, retry and check

- **Status:** the environment's name and protection, the number of workers whose heartbeat is
  live, and each flow in the code with its last run's state and time.
- **Runs:** the latest runs, newest first (`--flow`, `--limit` 1–100, default 20), each with its
  failed tasks (id, kind, row version).
- **Retry:** `GET /api/v1/tasks/<id>` gives its state and row version; `POST
  /api/v1/tasks/<id>/retry` with that row version calls the engine's `retry_task`
  (convention 13: 409 when it changed in between).
- **Check:** the command line sends the project's catalog (what `fcon build` writes) and the
  names of the settings the project gives values; the server answers findings in the project
  commands' form: `name-taken` (error) for a name another package declares there, and
  `setting-without-value` (error) for a declared setting with no default, no project value and
  no operator value there. They join the offline findings in one report.

### 7. Query logins: one per tenant and database, password derived, rotated at every upgrade

`fcon db upgrade` (as the owner) ensures, for every tenant, after the migrations, in one
transaction per tenant:

- a login role `fcon_q_<10 hex of SHA-256 of the database's name>_<tenant>` (at most 58 bytes:
  a tenant id has at most 40 characters): `LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 4`, member of no role, with `work_mem` 16 MB,
  `statement_timeout` at the most a query may take and `idle_in_transaction_session_timeout` 60 s
  set on the role as a second layer; `CONNECT` and `TEMP` on the database and nothing else. The
  database's hash keeps logins apart when several databases share one Postgres server
  (worktrees, tests), as roles belong to the whole server; dropping a database drops its logins
  (`scripts/worktree_env.py --drop`, the tests' throwaway databases).
- the schema `fcon_q_<tenant>`, owned by the owner, `USAGE` to that login only, and its views
  (decision 8);
- a new random salt in `fcon.query_login` (tenant, role name, salt), and the role's password set
  from `base64url(HMAC-SHA-256(FCON_SECRET_KEY, "fcon-query-login:" + role + ":" + salt))`, sent
  as a SCRAM verifier computed by the client, so the password itself never reaches a statement
  log.

The server derives the same password at each query and logs in with the app's address, its user
and password replaced; when Postgres refuses it, it tries `FCON_SECRET_KEY_PREVIOUS`, then
answers 503 naming `fcon db upgrade`. The password is never stored; a database dump alone does
not give it; every upgrade changes it. An upgrade without `FCON_SECRET_KEY` makes the roles and
views but sets no password, warning that `fcon query` is off until it runs with the key. A
tenant made later gets its login from the same function. The owner needs `CREATEROLE`, and on
Postgres 16 and later must be the role that created the logins (`docs/deploy.md`).

- **For the owner:** the agreed design says the credential is "kept encrypted". Here it is
  derived instead and never stored: the standard library has no cipher, so encrypting it needs a
  new dependency, and the key would sit on the same server either way. ADR 0033 proposes it.
- Rejected: `SET ROLE` from the app's connection (round 5: undone with `RESET ROLE`); one shared
  role with row security on a session setting (round 6: no setting may decide the tenant).

### 8. The views: datasets and versions, the tenant written in

In `fcon_q_<tenant>` (a schema outside `fcon`, an exception to convention 14 that ADR 0033
records), each view `WITH (security_barrier, security_invoker = false)`, its `WHERE tenant_id =`
the tenant as a literal built with psycopg's `sql.Literal`, owned by the owner, dropped and made
again in the upgrade's transaction: `datasets` (name, package, in the code or not, key field,
personal fields) and `versions` (dataset, slice, number, commit number, kind, state, the counts,
when read and sealed). Record state is not a view: its keys can be personal, and a view is the
same for every token, so keys and contents come only from the decoded tables, masked per query.
`security_barrier` keeps a query's own conditions from running before the tenant's.

### 9. Decoding the datasets a checked query reads, masked, on the query's connection

Only after the query passed its check (decision 10), and only for the datasets its table names
are: `"<dataset>"` (each present record: key, slice, version, commit number, record as JSON)
and `"<dataset>:changes"` (each change of each sealed version: version, commit number, key,
added/changed/deleted, record as JSON). A dataset's name always holds a dot, so it never matches
`datasets` or `versions`. For each, the server reads the blocks through the store (the app's
connection, scoped to the tenant), decodes them with pyarrow, and copies the rows over the
query's own connection into a temporary table `ON COMMIT DROP` with a random name, made there by
the tenant's login, then adds a temporary view under the readable name. Every name is built
with `sql.Identifier`. Each personal field's value becomes `"(masked)"`, and the key too when the
key field is personal, unless the token has the grant. At most 200 000 records are decoded per
query; beyond that the query is refused, saying to deliver the data to a database for reporting.
The transaction is always rolled back and the connection closed, so nothing outlives the query.

### 10. Checking the query: parsed by sqlglot, the checked tree is what runs

The text (at most 20 000 characters) is parsed with sqlglot's Postgres dialect. It must give
exactly one statement, a `SELECT` (or a set operation of them) with no `INTO` and no locking
clause. Then every node of the tree is checked, deny by default:

- its kind must be on an allowlist of node kinds (`fcon_server/query/allowed.py`): selects,
  joins, `WITH` (recursive too), columns, literals, comparisons, arithmetic, `CASE`, casts, JSON
  operators, and the functions named there (aggregates, window functions, text, number, date and
  JSON functions). Never `set_config`, `current_setting`, `pg_sleep`, the `query_to_xml` family,
  `ts_stat`, file, network, administration or bulk-allocation functions (`repeat`, `lpad`,
  `rpad`, `array_fill`, `generate_series`). A function sqlglot doesn't know is a node of its own
  kind, checked against a list of names;
- a cast must be to one of the plain types (text, numbers, boolean, date and time types,
  interval, json, jsonb, uuid): never a `reg*` type;
- a table must be unnamed by schema and be `datasets`, `versions`, a dataset of the tenant (or
  its `:changes`), or a name the query's own `WITH` defines.

The first refused node is named. The server then runs the SQL that sqlglot writes back from the
checked tree, never the user's text, after parsing it again and checking that it gives the same
tree. It is sent with the extended protocol, which Postgres allows only one statement through,
after `SET TRANSACTION READ ONLY` (the decoded tables and views are made first, as nothing can be
made once the transaction is read-only), `SET LOCAL statement_timeout` to what is left of the time
limit, and `SET LOCAL search_path` to the tenant's schema. At most row cap + 1 rows and at most 5
MB of answer are read; more says the answer was cut. Errors from Postgres come back as their
SQLSTATE and a fixed message, with Postgres's own text only for data and name errors (classes 22
and 42), which concern the query's own, already masked, data.

- Rejected: Postgres's dependency records of a temporary view (built-in functions and catalog
  tables are pinned, so no dependency is recorded for them: tried on Postgres 18); pglast, the
  Postgres parser itself (GPL-3.0 licence, against the product's MIT); patterns on the text.

### 11. Limits

`FCON_QUERY_ROW_CAP` (default 1000, 1–100 000) and `FCON_QUERY_TIME_LIMIT` (seconds, default 30,
1–300), read by the server (convention 1); the time limit covers decoding and running. Four
queries at once per tenant (the login's connection limit; Postgres's "too many connections"
becomes 429), and eight at once on the server whatever the tenant, so queries can't take the
database's connections from the app. A request body over 1 MB is refused. The container's memory
and disk limits are the last backstop (`docs/deploy.md`).

### 12. Every query recorded

Each query, refused or not, is a row in `fcon.query_run` (text, outcome `answered | refused |
timed_out | failed`, rows, cut or not, masked or not, milliseconds), written through the store,
so its audit record names the token. The log line has the request id, the token's id, the
outcome, rows and time, never the text.

### 13. Contract tests

Against a real database, as the tenant's login: `RESET ROLE`, `SET ROLE`, `set_config('role',
…)` and `set_config('search_path', …)` refused; reading `fcon.*` directly, another tenant's
schema and `pg_catalog` tables refused; two tenants with the same dataset name each count only
their own; a second query cannot see the first's temporary tables; the login has no role
membership and no privilege beyond its schema; `INSERT`, `DELETE`, data-changing `WITH`, two
statements, `COPY` and `DO` refused; a function inside a subquery, a `LATERAL` function, a window
function, an aggregate's `FILTER` and a cast to `regclass` refused; a trailing comment, `VALUES`
and `TABLE` answered; `SELECT INTO` and `FOR UPDATE` refused; a recursive `WITH` stopped by the
time limit; the login can read nothing of another database on the same server.

## Threats

| Who | Tries | Stopped by | Test |
|---|---|---|---|
| A stranger | calls the API without a token or with a guessed one | the router's check on every route; 256-bit tokens; same 401 for unknown, revoked, expired | every `/api/` route without a token; revoked and expired tokens |
| A viewer's or operator's token | retries, checks or queries beyond its role | `rights.require` in each service, refusal audited | each action with the role below |
| A developer's token | reads another tenant's data in a query | the tenant's own login, member of no role, views with the tenant written in, `security_barrier` | contract tests (decision 13) |
| A developer's token | changes data, the role or settings, or reads `fcon.*` | one parsed query only, allowlisted functions and tables, `READ ONLY`, no privileges | contract tests |
| A developer's token without the grant | reads personal fields | masked while decoding, before the query sees them | masked and unmasked answers |
| A developer's token | exhausts the server or database | time limit, row cap, decode cap, 4 queries per tenant, 1 MB body | slow query stopped; cut answer; fifth query refused |
| Someone on the network | reads a token in transit | https required except to the same machine | plain http refused before sending |
| Someone with a database dump or the statement log | logs in as a query login | the password is derived from the secret key, never stored, set as a SCRAM verifier | the stored row holds only the salt |
| A cloned repository | names its own address for an environment, to collect the developer's token | addresses and tokens only from the developer's environment or `fcon.local.toml`; no redirects followed | an address in `fcon.toml` refused; a redirect refused |

## Risks / Trade-offs

- [sqlglot reads a text differently from Postgres] → what runs is the SQL sqlglot writes from the
  checked tree, parsed again to the same tree; Postgres takes one statement only; and the login
  has no privilege beyond its views and temporary tables, so a gap in the check reaches only
  Postgres's own catalog, never `fcon` or another tenant's rows.
- [A query's literals in Postgres's error log] → Postgres logs a failing statement's text;
  `docs/deploy.md` says so, for the person who reads that log.
- [`fcon.query_run` keeps the query's text, which may hold personal literals] → kept like the
  audit log; its retention follows the audit log's (R15.10).

- [Decoding is slow for a large dataset] → the decode cap and the time limit; reporting goes to
  a database the team queries (R1.11).
- [A Postgres upgrade adds a function to `pg_catalog`] → the allowlist names functions; a new one
  is refused until added.
- [An upgrade not run after the secret key changes] → the previous key is tried; then 503 and a
  logged error with its runbook entry.
- [The owner user lacks `CREATEROLE` on a managed host] → the upgrade fails naming the right it
  needs; the deployment guide says so.

## Migration Plan

Adds only (convention 15): the tables `fcon.api_token`, `fcon.query_login`, `fcon.query_run`.
The per-tenant roles, schemas and views are made by the upgrade's step after the migrations,
every time, so a later migration changing a table also refreshes the views. To undo: leave
tokens unmade; `fcon query` refuses when no login exists. The previous release runs on the new
tables.

## Council

Adversarial review (owner's yes, 5-Dec-2026): author Claude Opus 5.5, reviewer Claude Sonnet
(the Codex CLI is not installed). Every required change was taken: operators and casts no longer
pass unchecked (a node-kind allowlist over sqlglot's tree replaced Postgres's dependency records,
which miss built-in functions); bulk-allocation and SQL-running functions refused; addresses only
from the developer's own settings and no redirects; decoding after the check and only of the
datasets read, every name an identifier; the password sent as a SCRAM verifier; logins dropped
with their database; work memory, a server-wide cap and an answer size cap; Postgres errors
reduced to SQLSTATE and fixed messages; no administrator tokens; the token lookup within the
request's tenant. Not taken: rotating only on demand (the agreed design asks for rotation, and
rotating at each upgrade costs nothing).
