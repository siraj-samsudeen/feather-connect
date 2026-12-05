## 1. First-time setup — `acceptance-tests/` exists; only what this change adds

- [x] 1.1 A page object for an environment: starts the server of the scenario's own (its database, `FCON_ENVIRONMENT`, `FCON_PROTECTED`), runs `fcon tokens add|revoke` on it, sets `FCON_ENV_<NAME>_URL` and `_TOKEN` for the user's commands, runs the server commands with `--json` and keeps exit code, output and JSON, reads the audit log; the texts the steps rely on live in it
- [x] 1.2 Helpers for the scenarios' data: a flow whose last run failed in its read task, and one whose delivery to "crm" failed (through the engine's functions, as the scheduler doesn't exist yet), an earlier version of a package recorded with an operator's setting value
- [x] 1.3 The migration that only adds `fcon.api_token` (design decision 1), arriving with the first test that needs it

## 2. Step definitions — one task per pending step group; each = fails for the right reason → implement → passes → commit

### Tokens

- [x] 2.1 server-commands: an administrator has made the token "ci" with the developer role on "staging"; When the user asks for the status of "staging" with that token; Then the answer names the environment "staging" (and a program reads it, with its exit code) — red → green → commit
- [x] 2.2 server-commands: the administrator has revoked the token "ci"; made it to last 1 day, 2 days ago; Then the command fails, saying the token is not valid …; to ask an administrator …; the audit log records the revocation — red → green → commit
- [x] 2.3 server-commands: the environment "staging" is set to a plain http address on another machine; Then … the address must start with https; the server receives nothing — red → green → commit

### Status, runs and retry

- [x] 2.4 server-commands: the flow "shop-flows.orders-sync" on "staging" whose last run failed (in its read task); Then the status shows it failed; the runs list shows the failed run first, with its failed read task — red → green → commit
- [x] 2.5 server-commands: whose delivery to "crm" failed; the user has an operator's (viewer's) token; When the user retries the failed delivery; Then the delivery is queued to run again; or fails, saying retrying needs an operator, and the audit log records the refusal — red → green → commit
- [x] 2.6 server-commands: the protected environment "production"; retries the failed delivery without a reason, or giving the reason …; Then it fails, saying "production" needs a reason …; or the audit log records the retry with the reason — red → green → commit

### Checking against an environment

- [x] 2.7 server-commands: its connector needs the setting "region" …; an earlier version of "shop-flows" is on "staging", where an operator has set "region" to "eu"; Then the check passes with no finding; or fails, saying "region" has no value on "staging" — red → green → commit


### A token belongs to its user (owner, 5-Dec-2026)

- [x] 2.8 server-commands: an administrator has made the token "ci" for the user "build-bot" (every token step now names its user); the administrator has made "build-bot" a viewer, or has disabled "build-bot"; Then retrying needs an operator; or the token is not valid — red → green → commit

## 3. What no scenario drives — each arrives with the inner test that needs it

- [x] 3.1 Tokens (decision 1): the token's form and SHA-256, unique name per tenant, roles, expiry bounds, revoke, `fcon tokens list` never showing a token; made and revoked through the store (audited)
- [x] 3.2 The API (decision 2): the gate's `/api/` prefix, the router's token check on every route (a test calls each route without a token), the same 401 for unknown, revoked and expired, the JSON error form and status codes, the 1 MB body limit, a foreign Origin still refused
- [x] 3.3 The server's settings: `FCON_PROTECTED`
- [x] 3.4 The command line (decision 4): `--env` names, addresses and tokens from the environment and `fcon.local.toml`, `[environments]` in `fcon.toml` refused, no redirect followed, https except to the same machine, answers as text and `--json`, exit codes, unreachable server, timeouts
- [x] 3.5 Status, runs, retry and check services (decisions 5 and 6): rights per action, reasons in protected environments, 409 on a changed task, a task that is not failed
- [x] 3.8 Tokens belong to users (design decision 1): the migration adding the optional user column (indexed, referencing the user), `--user` on `fcon tokens add` (an unknown or disabled user refused) and the user in `fcon tokens list`, the lower of the two roles and both grants at each request, a disabled user's or user-less token refused as not valid; docs and ADR 0032
- [x] 3.6 Docs: `docs/server-commands.md`, `docs/architecture.md`; ADR 0032, proposed; `fcon check --env` removes the `name-taken` finding (names are prefixed by package, R2.6)
- [x] 3.7 `openspec validate server-commands --type change --strict`, and every end-of-change check (ruff, pyright strict, vulture, deptry per package, pytest with 100% coverage, the acceptance suite)
