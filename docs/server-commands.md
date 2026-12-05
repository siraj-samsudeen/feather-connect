# The server commands

The server commands reach an environment — one server with its own database, such as staging or
production — from the command line on any machine: a developer's, CI's or an AI agent's. They
never need the database's address and never sign in to the dashboard: they call the server's JSON
API with an API token. Design: OpenSpec change `server-commands` (issue #57), decisions 1 to 6;
ADR 0032.

| Command | What it does | Least role |
|---|---|---|
| `fcon status --env <name>` | The environment's name, whether it is protected, its live workers, and each flow in the code with its last run | viewer |
| `fcon runs --env <name> [--flow <name>] [--limit N]` | The latest runs, newest first (20 unless told, 1 to 100), each with its failed tasks | viewer |
| `fcon retry <task id> --env <name> [--reason <text>]` | Queues a failed task to run again, at the row version just read | operator |
| `fcon check --env <name>` | The offline check (`docs/project-commands.md`), then what only the environment knows | developer |

Every command takes `--json`.

## Tokens

An administrator makes tokens on the server's machine, as `fcon users` is run there: on the
database the server's settings name.

```
fcon tokens add ci --user build-bot --role developer [--personal-data] [--expires-in-days 90]
fcon tokens list
fcon tokens revoke ci
```

- A token is `fcon_` and 43 URL-safe characters. `add` prints it once; the server keeps only its
  SHA-256, and `list` never shows it.
- A token belongs to a user (`--user`), and never acts above them. Give CI and agents users of
  their own (`fcon users add build-bot --role developer`). An unknown or disabled user is refused;
  `list` shows each token's user.
- Its role is viewer, operator or developer. No token is an administrator's: administration stays
  on the server's machine. At each request the token acts with the lower of its own role and its
  user's role now: make the user a viewer (`fcon users set-role build-bot viewer`) and their
  operator's token can no longer retry.
- While its user is disabled (`fcon users disable build-bot`), a token is refused like an unknown
  one; enabling the user brings it back, unless it was revoked or has expired. Users are never
  removed, only disabled.
- `--personal-data` grants it personal data unmasked, and only when its user has that grant too:
  the grant is carried with the token's caller, but no command uses it yet; `fcon query` (issue
  83) will.
- It lasts 90 days unless told, at most 365. `revoke` stops it at once. Making and revoking are
  in the audit log; the token's actions are recorded as `token:<id>`.
- A token lives in one server's database, so it works only in that environment. Its name is 1 to
  64 of `a-z`, `0-9`, `.`, `_` and `-`, unique in the tenant, revoked or not.

## Naming an environment

`--env <name>` takes letters, digits, `-` and `_`. The command line looks for, in order:

| What | First | Else |
|---|---|---|
| The address | `FCON_ENV_<NAME>_URL` | `url` under `[environments.<name>]` in `fcon.local.toml` |
| The token | `FCON_ENV_<NAME>_TOKEN` | `token` under `[environments.<name>]` in `fcon.local.toml` |

`<NAME>` is the name upper-cased, `-` as `_`: `--env eu-staging` reads `FCON_ENV_EU_STAGING_URL`.
`fcon.local.toml` is the project's (found from the current folder upwards), else the current
folder's; git ignores it.

```toml
# fcon.local.toml
[environments.staging]
url = "https://staging.example.com"
token = "fcon_..."
```

- Neither ever comes from `fcon.toml`: a checked-in address paired with your own token could send
  that token to a host a cloned project names. An `[environments]` table in `fcon.toml` is
  refused.
- An address must start with `https://`, except to this machine (`localhost`, `127.0.0.1`,
  `::1`), and names no user or password (`https://user:...@host` is refused): the token says who
  you are. Anything else is refused before a byte is sent. A query or fragment in the address is
  dropped, and messages show only its `scheme://host:port`.
- Spaces and line breaks around the token are dropped; a token with any other character than
  letters, digits, `-` and `_` is refused, without showing it.
- A redirect is never followed: it would carry the token elsewhere. Give the address the server
  answers at itself.
- A command waits at most 60 seconds at each step: to connect, and for each part of the answer
  (a server answering slowly but steadily can take longer). An answer over 5 MB is not the API's.
- A call to this machine never goes through a proxy, as plain http would show the proxy the
  token; a call elsewhere uses the proxy your settings name (`HTTPS_PROXY`), through which https
  stays encrypted.

## A protected environment

A server started with `FCON_PROTECTED=on` needs a reason for every change made through the API:
`fcon retry` without `--reason` is refused, saying the environment needs a reason, and the
refusal is in the audit log. The reason, at most 500 characters on one line (no control
character), goes on the change's audit record.

## `fcon check --env`

The command line sends the environment the package's catalog (what `fcon build` writes) and the
names of the settings `fcon.toml` gives values, never their values. The server adds one kind of
finding, an error:

| Code | When |
|---|---|
| `setting-without-value` | a source's or destination's setting with no default in the code, no value in `fcon.toml`, and no operator's value in that environment |

Names shared with another package need no check: recording takes only names prefixed with the
package's own. With an environment, the offline warning `setting-without-value` gives way to the environment's
answer. A package that cannot be imported, or whose name the catalog cannot take, is not sent.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Fine |
| 1 | `fcon check --env`: a finding is an error |
| 2 | A problem a person fixes: a bad argument, no address or token, an address not https, the server out of reach or silent, the token not valid, a role too low, no reason in a protected environment, a task changed or not retryable |

## The JSON answer (schema 1)

With `--json` a command prints one JSON object on stdout, in the project commands' form
(`docs/project-commands.md`): `schema`, `command`, `ok`, `exit_code` and `findings`, then the
command's own fields. Later versions only add fields. A problem is one finding, `level` `error`,
its `where` `environment <name>`, and the `code` below or the server's own.

| Field | In | Meaning |
|---|---|---|
| `environment`, `protected`, `live_workers` | `status` | the server's environment name (`FCON_ENVIRONMENT`), whether it is protected, how many workers were heard from in the last 30 seconds |
| `flows` | `status` | each flow in the code, by name: `name`, `last_run_state` (`queued`, `running`, `succeeded`, `failed`, `cancelled`, `skipped`, or `null` before its first run), `last_run_at` (ISO 8601, or `null`) |
| `runs` | `runs` | newest first: `id`, `flow`, `state`, `started_by`, `created_at`, `failed_tasks` (`id`, `kind`, `row_version`) |
| `task` | `retry` | the task as it is now: `id`, `kind`, `state` (`queued`), `row_version`, `flow` |
| `environment` | `check --env` | the name given to `--env`, beside the fields `fcon check` gives |

The command line's own codes: `bad-environment-name`, `environments-in-project`, `no-address`,
`no-token`, `bad-token`, `address-not-https`, `address-has-user`, `bad-toml`, `token-not-valid`,
`redirect-refused`, `cannot-reach`, `no-answer`, `unexpected-answer`, and `usage` for a bad
argument.

## The API

The commands call `/api/v1/` with `Authorization: Bearer <token>`; a program can too. Every
route checks the token: a missing, unknown, revoked or expired one, or one whose user is disabled, gets the same 401, logged on
the server with the request id, never the token. Requests work in the token's tenant. A body is
one JSON object of at most 1 MB. A flow's name asked for is at most 300 characters; neither it
nor a reason holds a control character.

| Route | Body | Answer |
|---|---|---|
| `GET /api/v1/status` | | the status fields above |
| `GET /api/v1/runs?flow=<name>&limit=<1-100>` | | `{"runs": [...]}` |
| `GET /api/v1/tasks/<id>` | | the task |
| `POST /api/v1/tasks/<id>/retry` | `{"row_version": N, "reason": "..."}` | the task, queued |
| `POST /api/v1/check` | `{"catalog": {...}, "settings": {"<full name>": ["<setting>", ...]}}` | `{"findings": [...]}` |

A refusal is `{"error": {"code", "message", "fix"}}`:

| Status | Code | When |
|---|---|---|
| 401 | `token-not-valid` | no live token |
| 403 | `not-allowed` | the token's role is below the action's (the refusal is audited) |
| 404 | `not-found` | no task of the tenant has the id |
| 409 | `changed-by-someone-else` | the task is no longer at the row version sent |
| 409 | `not-retryable` | only a failed deliver task, or a failed seal task of a day's run still open, is retried; a failed run is started again |
| 413 | `body-too-large` | the body is over 1 MB |
| 422 | `needs-a-reason` | a change in a protected environment without a reason |
| 422 | `bad-request` | a parameter or body not of the form above |
| 503 | `database-unavailable` | the server cannot reach its database |

There are no API description pages, no CORS headers and no cookies; a change sent from another
site's page (its `Origin` not the server's) is refused.
