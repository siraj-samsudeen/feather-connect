# ADR Review Manifest

- Status: completed
- Review date: 2026-12-01

## Review Summary

ADR review completed for this change. Three repository-level ADRs, accepted by the owner on 3-Dec-2026 (proposed for the owner to
decide on the PR). Main took 0019 to 0027 while this change was planned, so its ADRs are 0028 to
0030. None supersedes an earlier ADR: 0029 and 0030 record exceptions to conventions 11, 12 and 14 and to ADRs 0009 and 0014, which stay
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
- [0009 A tenant on every row and call](../../../adr/0009-tenants-on-every-row.md): in force; 0030
  records the engine's cross-tenant claim as a narrow exception.
- [0010 Database upgrades](../../../adr/0010-database-upgrades.md): unchanged; one migration that
  only adds.
- [0011 The store lives in fcon-server](../../../adr/0011-store-in-fcon-server.md): unchanged.
- [0012 UUIDv7 ids](../../../adr/0012-uuidv7-ids.md): unchanged; task tokens come from `new_id()`.
- [0013 Concurrency](../../../adr/0013-concurrency.md): in force, and this change builds the
  `SKIP LOCKED` claiming with leases it promised.
- [0014 The audit log is written by the store](../../../adr/0014-audit-log-and-two-roles.md): in
  force; 0030 records the engine's own moves as written without audit records.
- [0015 Container setup](../../../adr/0015-container-setup.md): unchanged.
- [0016 Users, roles and one rights check](../../../adr/0016-users-roles-and-one-rights-check.md):
  unchanged; an operator's cancel or retry goes through the service layer when its page or command
  comes.
- [0017 Sessions in the database](../../../adr/0017-sessions-in-the-database.md): unchanged.
- [0018 Passwords with argon2id](../../../adr/0018-passwords-with-argon2id.md): unchanged.
- [0019 Catalog and operator settings](../../../adr/0019-catalog-and-operator-settings.md): in
  force; the engine's flow references now point at the catalog's entries, and its numbers will
  come from the operator settings.
- [0020 Sealed versions and record state](../../../adr/0020-sealed-versions-and-record-state.md),
  [0024 Read and sealing locks](../../../adr/0024-read-and-sealing-locks.md): in force; the seal
  task calls sealing and the read lock through #35's interface.
- [0021](../../../adr/0021-pyarrow-for-record-blocks.md), [0022](../../../adr/0022-bulk-data-rows-audited-per-version.md),
  [0023](../../../adr/0023-record-blocks-parquet-by-day.md), [0025](../../../adr/0025-shared-core-in-the-flow-library.md),
  [0026](../../../adr/0026-test-kit-in-the-flow-library.md), [0027](../../../adr/0027-project-files-and-command-answers.md):
  unchanged by this change.

## New Durable ADRs Created

- [0028 Durable execution: our own engine, on Postgres, behind a small interface](../../../adr/0028-our-own-engine-on-postgres.md) (D-03)
- [0029 Leases and every expiry use the database's clock](../../../adr/0029-database-clock-for-expiries.md)
- [0030 The engine's exceptions: claiming across tenants, and its own moves without audit records](../../../adr/0030-engine-exceptions-to-tenant-scope-and-audit.md)
