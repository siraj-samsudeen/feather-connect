## Why

A developer can write, check, run and test a flow on their own machine (issues 50 to 52), but
nothing on the command line reaches a server: they cannot see what runs there, retry a failed
delivery, or check a project against what an environment already holds. The packaging builds
(issues 65, 67, 68 and 69) and `fcon query` (issue 83) are blocked by this one: their commands
go through the API and tokens built here.

This change is build 7 of the SDK design (issue 49, points 1–8, review rounds 1–6), scoped by
the owner on 5-Dec-2026 (issue 57: answer A, then `fcon query` moved to M1.1 as issue 83): the
API tokens, the token-authenticated API and the command plumbing, `fcon status`, `fcon runs`,
`fcon retry`, `fcon check --env`, and `--reason` in protected environments.

What people get: an administrator gives a developer, an operator, CI or an AI agent a token for
one environment, with a role. With it, from any machine and without the database's address,
they see the environment's flows and runs, retry a failed delivery, and check a project against
the environment, every answer also readable by a program.

## What Changes

- **API tokens:** `fcon tokens add|list|revoke`, run by an administrator on the server's
  machine. A token has a name, a role (viewer, operator or developer), the personal-data grant
  or not (for `fcon query` later), and an expiry; it is shown once and stored only as a hash.
  Unknown, expired and revoked tokens are refused the same way.
- **The API:** a JSON API under `/api/v1/` on the server, answered only to a valid token, every
  route checking the token's role through the one rights check; refusals are audited.
- **Environments on the command line:** a server command takes `--env <name>`; the address and
  token come from environment variables or the developer's local settings file, never from the
  project's shared files; a token is never sent over plain http except to the developer's own
  machine, and never follows a redirect.
- **`fcon status`:** the environment's name, whether it is protected, its workers, and each
  flow's last run.
- **`fcon runs`:** the latest runs, of every flow or one, with their failed tasks.
- **`fcon retry`:** retries a failed delivery task (the engine's rules decide what can be
  retried); in a protected environment it needs `--reason`, which goes on the audit record.
- **`fcon check --env`:** the offline check, plus what only the environment knows: a setting
  with no value in the code, the project or the environment.
- Every server command answers as text or `--json`, with the exit codes of the project commands.

## Capabilities

### New Capabilities

- `server-commands`: tokens for an environment, and the commands that reach it: its status, its
  runs, retrying a delivery, checking a project against it, reasons in a protected environment.

### Modified Capabilities

None. The offline `fcon check` keeps its promises; checking against an environment is a
server command's promise (`server-commands`).

## How we will know it is broken

- Every API refusal (bad token, not allowed, no reason) is logged with the request id, and the
  token's id when known, never the token; refusals of rights and reasons are audited.
- No new alert: the API's errors show in the server's log like any page's.

## Impact

- Code: `fcon_server.api` (new: the API router and its services), `fcon_server.users.tokens`
  (new), the gate (the API's prefix), the rights (new actions), the server's settings
  (protected), `fcon_cli` (`tokens`, the server commands, `check --env`, environments).
- Database: the table `fcon.api_token`. Adds only (convention 15).
- Dependencies: none new. The command line calls the API with the standard library.
- Docs: `docs/server-commands.md` (new: commands, environments, JSON, exit codes),
  `docs/architecture.md`; ADR 0032 (API tokens and the API), proposed.
- Not in this change (owner, 5-Dec-2026): `fcon query` (issue 83, M1.1); `publish`, `install`,
  `switch` and `promote` (issues 65, 67, 68, 69); `fcon holds`, the token's approver right
  (issue 36); making tokens on the dashboard.
