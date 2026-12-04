# ADR Review Manifest

- Status: completed
- Review date: 2026-12-04

## Review Summary

One new repository-level ADR, accepted by the owner on 4-Dec-2026 (proposed for the owner to decide on the PR). It supersedes none:
ADR 0021 (pyarrow for the stored blocks) stays as it is; 0031 adds the flow library as a second
user of the same locked package.

## In-Force ADRs Reviewed

- [0002 Three packages](../../../adr/0002-three-packages.md): unchanged; the host side is in
  `fcon-sdk`, the supervisor side in `fcon-server`, and the flow library still imports neither
  the server nor the command line.
- [0005 psycopg, sync, plain SQL](../../../adr/0005-psycopg-sync-plain-sql.md): unchanged; the
  supervisor writes through #35's reading and #43's engine.
- [0006 Settings from environment variables](../../../adr/0006-settings-from-environment-variables.md):
  unchanged; a host gets no `FCON_*` variable at all.
- [0009 A tenant on every row and call](../../../adr/0009-tenants-on-every-row.md): in force; the
  read session works in the claimed task's tenant.
- [0021 pyarrow reads and writes the record blocks](../../../adr/0021-pyarrow-for-record-blocks.md):
  in force; its column encoding moves into the flow library, byte for byte.
- [0025 The shared core lives in the flow library](../../../adr/0025-shared-core-in-the-flow-library.md):
  in force; the boundary codec sits beside the core in the flow library, which the server
  imports.
- [0028](../../../adr/0028-our-own-engine-on-postgres.md), [0029](../../../adr/0029-database-clock-for-expiries.md),
  [0030](../../../adr/0030-engine-exceptions-to-tenant-scope-and-audit.md): in force; each block
  renews the task's lease through the engine.
- Every other ADR: unchanged by this change.

## New Durable ADRs Created

- [0031 The flow library depends on pyarrow; blocks cross the host boundary as Arrow IPC](../../../adr/0031-pyarrow-in-the-flow-library.md)
