# ADR Review Manifest

- Status: completed
- Review date: 2026-11-29

## Review Summary

One new repository-level ADR: where the shared core lives (0025, accepted by the owner, 30-Nov-2026). The other choices of this build are in `design.md`.

## In-Force ADRs Reviewed

- [0001 Python 3.14 only](../../../adr/0001-python-3-14-only.md): the SDK uses only the standard library
- [0002 Three packages](../../../adr/0002-three-packages.md): still three; the server now imports the flow library, which still imports neither of the others
- [0008 fcon as the technical name](../../../adr/0008-fcon-technical-names.md): `fcon_sdk`, `fcon_sdk.core`, the `x-fcon-secret` schema key
- [0019 Catalog and operator settings](../../../adr/0019-catalog-and-operator-settings.md): the SDK writes the definitions file it reads
- [0020 Sealed versions and record state](../../../adr/0020-sealed-versions-and-record-state.md): fingerprints and keys keep their spelling, moved into the core

## New ADRs

- [0025 The shared core lives in the flow library](../../../adr/0025-shared-core-in-the-flow-library.md)
