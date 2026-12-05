## Context

The contract is issue 49 (points 1–8, review rounds 1–6; later rounds win), with the data
model's query interface (issue 31, round 3 amendments), scoped by the owner on 5-Dec-2026
(issue 57, answer A). On `main` today: the store and its audit log (ADR 0014), users and the one
rights check (ADR 0016), the catalog and operator settings (ADR 0019), stored versions and
record state (ADRs 0020–0023), the engine's runs, tasks and operator actions (ADR 0028), and
workers. There is no JSON API and no token yet.

```mermaid
flowchart LR
  dev["Developer, CI or agent<br/>fcon status / runs / retry / check --env"]
  admin["Administrator on the server's machine<br/>fcon tokens add / list / revoke"]
  subgraph server["fcon server"]
    gate["Gate<br/>/api/ open to the API's own check"]
    api["API router /api/v1<br/>token → caller → rights.require"]
    svc["Services<br/>status, runs, retry, check"]
  end
  pg[("Postgres<br/>fcon schema, as the app role")]
  dev -- "https, Bearer token" --> gate --> api --> svc
  svc -- "pool, scoped to the tenant" --> pg
  admin --> pg
```

## Goals / Non-Goals

**Goals:** API tokens; the token-authenticated API and the command plumbing the packaging builds
and `fcon query` (issue 83) reuse; `fcon status`, `runs`, `retry`, `check --env`; `--reason` in
protected environments.

**Non-Goals (owner, 5-Dec-2026):** `fcon query` (issue 83, M1.1); `publish`, `install`, `switch`, `promote` (issues 65–69);
`fcon holds`, the approver right, views of deliveries and cross-references (issue 36); tokens
on the dashboard; per-package token limits.

## Decisions

### 1. A token is its own row, belongs to a user, and is made by an administrator on the server's machine

`fcon tokens add <name> --user <user> --role viewer|operator|developer [--personal-data]
[--expires-in-days N]` (default 90, at most 365), `fcon tokens list`, `fcon tokens revoke <name>`,
run like `fcon users`, as `system:fcon-tokens`, on the database the settings name. No token carries
the administrator's role: administration stays on the server's machine. The token is `fcon_` and
43 URL-safe characters (32 random bytes), printed once; the table `fcon.api_token` keeps its
SHA-256 (a secret column, indexed), its name (unique per tenant), its user, role, personal-data
grant, expiry and revocation time. The lookup is scoped to the request's tenant like every other
read (in M1 `default`, from `request_tenant()`), never read across tenants. A request's actor is
`token:<id>`.

**A token never acts above its user (owner, 5-Dec-2026, answer A on #57; R10.13).** At each
request the token and its user are read together: the token acts with the lower of its own role
and the user's role now, and the personal-data grant needs the user's grant too; a disabled user's
token is refused with the same 401 as any token that is not valid. CI and agents get users of
their own. Users are never removed, only disabled, so "revoked when the user is removed" has
nothing to act on yet. The user column is added by its own migration, optional for the rows a
development database may already hold; a token with no user is refused like an unknown one.

- Rejected (by the owner): tokens apart from users, revoked by hand.
- Rejected: Argon2 for the hash (a 256-bit random token can't be guessed, and a slow hash on every
  API call only costs); tokens that never expire; administrator tokens.

### 2. One JSON API under `/api/v1/`, closed by the router's own check

The gate opens the prefix `/api/` (no session, no sign-in redirect; a change from another site's
Origin is still refused); the path is matched exactly as Starlette routes it, and tests try
`/API/`, `//api/` and `/api/../`. The API router carries one dependency on every route: it reads
`Authorization: Bearer <token>`, finds the live row by hash, and gives a `Caller` with the
token's role, plus the grant. Unknown, revoked and expired tokens get the same 401, logged with
the request id (not audited: no caller is known). Each route then calls its service, which calls
`rights.require` (refusals audited, 403). Answers are JSON; errors are `{"error": {"code",
"message", "fix"}}` with 401, 403, 404, 409 (changed by someone else), 413 (body over 1 MB), 422
(needs a reason) and 503 (database unavailable). No OpenAPI or docs routes (already off), no CORS headers, no cookies read, so
no form token. A test lists every route under `/api/` and calls each without a token.

- Rejected: the dashboard's session cookie from the command line (a sign-in flow in a terminal,
  and forged requests to defend against); a separate API process (a second thing to deploy).

### 3. Services shared with the pages to come

Each command is a function in `fcon_server` taking the store, the `Caller` and plain values, and
giving dataclasses: `api/status.py`, `api/runs.py` (with retry) and `api/check.py`. The routes only turn JSON into calls and dataclasses into JSON, so a page can call the
same service (AGENTS.md § Front end).

### 4. Environments on the command line: names, addresses and tokens, all local

`--env <name>` (letters, digits, `-`, `_`). The address is `FCON_ENV_<NAME>_URL`, else
`[environments.<name>] url` in `fcon.local.toml`; the token is `FCON_ENV_<NAME>_TOKEN`, else
`[environments.<name>] token` in `fcon.local.toml`. Neither comes from `fcon.toml`: a checked-in
address paired with a developer's own token could send that token to a host a cloned repository
names. An `[environments]` table in `fcon.toml` is refused, naming `fcon.local.toml`. An address
must be `https://`, except to `localhost`, `127.0.0.1` or `::1`; anything else is refused before a
byte is sent. The command line calls the API with the standard library (`urllib`), follows no
redirect (a redirect would carry the token elsewhere), and waits at most 60 seconds.

Answers: text through the error helper, or `--json` (one object, documented in
`docs/server-commands.md`). Exit codes as the project commands: 0 fine, 1 failing findings
(`check --env`), 2 a problem a person fixes (no address or token, unreachable, token refused,
not allowed).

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
  (convention 13: 409 when it changed in between). The engine's rules decide what can be
  retried (#42, #43): a failed delivery task, or the seal task of a day's run still open; a
  failed run is final, and anything else is answered 409 `not-retryable`.
- **Check:** the command line sends the project's catalog (what `fcon build` writes) and the
  names of the settings the project gives values; the server answers findings in the project
  commands' form: `setting-without-value` (error) for a declared setting with no default, no
  project value and no operator value there (an operator's value exists only for an entry the
  server already holds, from an earlier version). They join the offline findings in one report.
  Names shared with another package need no check: recording accepts only names prefixed with
  the package's own (R2.6), and a package's own duplicates are found offline.

### 7. `fcon query` moved to issue 83

Decisions on `fcon query` (logins and views per tenant, decoding with masking, checking the
query, limits, recording, contract tests) were drafted here and passed the adversarial review;
the owner moved the query to M1.1 on 5-Dec-2026, so they went with it to issue 83, with ADRs
0033 and 0034 as drafts there.

## Threats

| Who | Tries | Stopped by | Test |
|---|---|---|---|
| A stranger | calls the API without a token or with a guessed one | the router's check on every route; 256-bit tokens; same 401 for unknown, revoked, expired | every `/api/` route without a token; revoked and expired tokens |
| A viewer's or operator's token | retries, checks or queries beyond its role | `rights.require` in each service, refusal audited | each action with the role below |
| Someone on the network | reads a token in transit | https required except to the same machine | plain http refused before sending |
| A cloned repository | names its own address for an environment, to collect the developer's token | addresses and tokens only from the developer's environment or `fcon.local.toml`; no redirects followed | an address in `fcon.toml` refused; a redirect refused |

## Risks / Trade-offs

- [A token leaks from CI or a laptop] → expiry (at most 365 days), revoke at once, every use
  logged with the token's id; no token can administer.
- [The packaging builds need more from the API] → they add routes on the same check, rights and
  error form (issues 65–69).

## Migration Plan

Adds only (convention 15): the table `fcon.api_token`, then its optional user column with its
index and reference to the user. To undo: make no tokens; the API answers
401 to every call. The previous release runs on the new table.

## Council

Adversarial review (owner's yes, 5-Dec-2026): author Claude Opus 5.5, reviewer Claude Sonnet
(the Codex CLI is not installed). Taken for what stays here: addresses and tokens only from the
developer's own settings and no redirects followed; no administrator tokens; the token lookup
within the request's tenant; a 401 logged, not audited; path variants of `/api/` tested; no
CORS, no API description pages. The review's findings on `fcon query` went with it to issue 83.
