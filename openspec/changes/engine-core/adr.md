# ADR Review Manifest

- Status: completed
- Review date: 2026-12-01

## Review Summary

ADR review completed for this change. Three repository-level ADRs are proposed, for the owner to
decide on the PR. Numbers 0019 to 0024 are left to the builds running beside this one (#35 takes
0020 to 0024), so this change starts at 0025, as the issue says. None supersedes an earlier ADR:
0026 and 0027 record exceptions to conventions 11, 12 and 14 and to ADRs 0009 and 0014, which stay
in force for everything else.

## In-Force ADRs Reviewed

- [0001 Python 3.14 only](../../../adr/0001-python-3-14-only.md): unchanged.
- [0002 Three packages](../../../adr/0002-three-packages.md): unchanged; the engine is in
  `fcon-server`, never in the SDK.
- [0003 Pages rendered on the server](../../../adr/0003-pages-rendered-on-the-server.md):
  unchanged; this change has no page.
- [0004 Postgres 18 and later only](../../../adr/0004-postgres-18-only.md): unchanged; no
  extension is needed.
- [0005 psycopg, sync, plain SQL](../../../adr/0005-psycopg-sync-plain-sql.md): unchanged; the
  engine's SQL is plain, in its store module.
- [0006 Settings from environment variables](../../../adr/0006-settings-from-environment-variables.md):
  unchanged; the engine's numbers are per flow and are handed in by its caller, not settings.
- [0007 A strict content policy](../../../adr/0007-strict-content-policy.md): unchanged.
- [0008 fcon as the technical name](../../../adr/0008-fcon-technical-names.md): unchanged; the
  tables are `fcon.run`, `fcon.task` and `fcon.task_attempt`, the logger `fcon.engine`.
- [0009 A tenant on every row and call](../../../adr/0009-tenants-on-every-row.md): in force; 0027
  records the engine's cross-tenant claim as a narrow exception.
- [0010 Database upgrades](../../../adr/0010-database-upgrades.md): unchanged; one migration that
  only adds.
- [0011 The store lives in fcon-server](../../../adr/0011-store-in-fcon-server.md): unchanged.
- [0012 UUIDv7 ids](../../../adr/0012-uuidv7-ids.md): unchanged; task tokens come from `new_id()`.
- [0013 Concurrency](../../../adr/0013-concurrency.md): in force, and this change builds the
  `SKIP LOCKED` claiming with leases it promised.
- [0014 The audit log is written by the store](../../../adr/0014-audit-log-and-two-roles.md): in
  force; 0027 records the engine's own moves as written without audit records.
- [0015 Container setup](../../../adr/0015-container-setup.md): unchanged.
- [0016 Users, roles and one rights check](../../../adr/0016-users-roles-and-one-rights-check.md):
  unchanged; an operator's cancel or retry goes through the service layer when its page or command
  comes.
- [0017 Sessions in the database](../../../adr/0017-sessions-in-the-database.md): unchanged.
- [0018 Passwords with argon2id](../../../adr/0018-passwords-with-argon2id.md): unchanged.

## New Durable ADRs Created

- [0025 Durable execution: our own engine, on Postgres, behind a small interface](../../../adr/0025-our-own-engine-on-postgres.md) (D-03)
- [0026 Leases and every expiry use the database's clock](../../../adr/0026-database-clock-for-expiries.md)
- [0027 The engine's exceptions: claiming across tenants, and its own moves without audit records](../../../adr/0027-engine-exceptions-to-tenant-scope-and-audit.md)
