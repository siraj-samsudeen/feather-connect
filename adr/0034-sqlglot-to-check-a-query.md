# 0034. The server depends on sqlglot to parse and check a user's query

- Status: proposed
- Date: 2026-12-05
- Decision-makers: the project owner
- Decided in: issue #57 (issue #49 round 5: "exactly one statement, parsed as a SELECT; only allowlisted functions")

## Context and Problem Statement

A user's query must be checked before it runs: one select, only allowed functions, casts and
tables. Postgres's dependency records of a view were tried first: built-in functions and catalog
tables are pinned, so nothing is recorded for them. Patterns on the text miss quoting, comments
and Postgres's many forms.

## Considered Options

- sqlglot (MIT, pure Python, maintained by Tobiko Data, frequent releases, on PyPI as
  `sqlglot`): parse with its Postgres dialect, check every node against an allowlist, run the SQL
  it writes back from the checked tree.
- pglast, Postgres's own parser as a library: exact, with wheels for every platform, but
  licensed GPL-3.0-or-later.
- Postgres's dependency records of a temporary view.

## Decision Outcome

Chosen option: "sqlglot", because it is MIT like the product, pure Python (no build step on any
platform), and its tree lets the check deny by default. To close the gap between how sqlglot and
Postgres read a text, the server never runs the user's text: it runs the SQL sqlglot writes from
the checked tree, after parsing it again to the same tree, and Postgres takes it as one
statement only. The login's lack of privileges stays the real boundary.

### Consequences

- Good, because a node kind, function or cast the allowlist doesn't name is refused.
- Bad, because a valid Postgres query sqlglot can't parse is refused; the refusal says so.
- Bad, because one more dependency to audit and update (a few MB, no compiled code).
- Rejected: pglast (GPL-3.0 in an MIT product); dependency records (blind to built-ins).
