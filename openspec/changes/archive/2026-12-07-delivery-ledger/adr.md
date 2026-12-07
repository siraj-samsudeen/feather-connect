# ADR Review Manifest

- Status: completed
- Review date: 2026-12-06

## Review Summary

The choices of this change that are hard to undo once deliveries exist are two new ADRs, both
**accepted** by the owner at the merge (7-Dec-2026). The rest are in `design.md`.

## In-Force ADRs Reviewed

- [0013 Concurrency](../../../adr/0013-concurrency.md): moves at the row version read; a block done once by a unique row
- [0020 Sealed versions and record state](../../../adr/0020-sealed-versions-and-record-state.md): deliveries point to versions; state deliveries read the snapshot
- [0022 Bulk data rows audited per version](../../../adr/0022-bulk-data-rows-audited-per-version.md): answer blocks are bulk rows
- [0023 Record blocks by day](../../../adr/0023-record-blocks-parquet-by-day.md): answer blocks follow it
- [0024 Read and sealing locks](../../../adr/0024-read-and-sealing-locks.md): a route start takes the same locks in the same order
- [0028 Our own engine on Postgres](../../../adr/0028-our-own-engine-on-postgres.md): the deliver task and its delivery move in one transaction
- [0032 API tokens and the API](../../../adr/0032-api-tokens-and-the-api.md): the approver grant follows the personal-data grant's rule

None is superseded.

## New Durable ADRs Created

- [0033 The delivery ledger](../../../adr/0033-the-delivery-ledger.md)
- [0034 A route starts from the snapshot](../../../adr/0034-route-starts-from-the-snapshot.md)
