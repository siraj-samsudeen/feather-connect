# 0032. Server commands reach the server through a JSON API with tokens an administrator makes

- Status: proposed
- Date: 2026-12-05
- Decision-makers: the project owner
- Decided in: issue #57 (build 7 of issue #49, point 7 and round 1's server commands)

## Context and Problem Statement

Issue 49 agreed that server commands (`status`, `runs`, `retry`, `query`, and later `publish`,
`install`, `switch`, `promote`) go "through the API with a token", over the same service layer
as the dashboard, and that a token carries its environment, role and personal-data grant. The
server had pages and sessions only: no API and no token.

## Considered Options

- A JSON API under `/api/v1/`, every route behind one token check on its router; tokens are
  rows of their own, made by an administrator on the server's machine, stored as SHA-256.
- The dashboard's session cookie, got by signing in from the terminal.
- Tokens owned by users, their rights capped by the user's.

## Decision Outcome

Chosen option: "a JSON API with tokens of their own", because CI and AI agents have no user and
no browser, one check on the router closes every route by default, and a 256-bit random token
needs no slow hash. A token has a name, a role (viewer, operator or developer: administration
stays on the server's machine), the personal-data grant or not, and an expiry (90 days by
default, at most 365); it is shown once. Its actor is `token:<id>`, its rights go through the
one rights check (ADR 0016), and refusals are audited. Addresses and tokens on the command line
come only from the developer's environment or `fcon.local.toml`, over https except to the same
machine, with no redirect followed.

### Consequences

- Good, because the packaging commands (issues 65–69) add routes and commands on the same
  check, rights and error form.
- Good, because the services stay apart from the routes, so a page can call the same one.
- Bad, because a token is a long-lived secret on someone's machine or in CI; expiry and revoke
  limit the harm.
- Rejected: session cookies (a sign-in flow in a terminal, forged requests to defend against);
  user-owned tokens (no user for CI or agents, two rules on every request).
