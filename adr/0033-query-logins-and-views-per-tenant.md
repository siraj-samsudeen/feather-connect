# 0033. `fcon query` runs as a login of the tenant's own, over a schema of views per tenant; its password is derived, never stored

- Status: proposed
- Date: 2026-12-05
- Decision-makers: the project owner
- Decided in: issue #57; the contract is issue #49 rounds 4–6 and issue #31's query interface

## Context and Problem Statement

R1.11 lets a developer query a dataset's stored data in SQL, read-only, within the tenant.
Issue 49 round 5 rejected switching role on the app's connection (a query can undo it), and
round 6 asked for one login role per tenant, member of no role, one unpooled connection per
query, and a schema of views per tenant with the tenant id written in. Issue 31 adds that the
role's credential is "kept encrypted, and rotated".

## Considered Options

- A login per tenant and database, `fcon_q_<database hash>_<tenant>`, made by `fcon db upgrade`
  as the owner; its password derived as HMAC-SHA-256 of the server's secret key and a stored
  salt, sent as a SCRAM verifier, the salt renewed at every upgrade.
- The same login, its random password stored encrypted with the secret key.
- One shared query role with row security on a session setting.

## Decision Outcome

Chosen option: "a derived password", because the standard library has no cipher (encrypting
needs a new dependency), the key sits on the same server either way, and a password that is
never stored can't be read from a dump or a statement log. The login's name holds a hash of the
database's name, because roles belong to the whole Postgres server and several databases share
one in development and tests. Its schema, `fcon_q_<tenant>`, sits outside the `fcon` schema, an
exception to convention 14, so that the login can be given that schema alone. Views are
`security_barrier`, owned by the owner, the tenant a literal.

### Consequences

- Good, because nothing a query can set decides its tenant, and the login has nothing to switch to.
- Good, because each upgrade rotates every login's password at no cost.
- Bad, because the owner user needs `CREATEROLE` (on Postgres 16 and later it manages only the
  roles it made), and the upgrade step needs `FCON_SECRET_KEY`.
- Bad, because a secret key change stops `fcon query` until the next upgrade, unless the old key
  stays as `FCON_SECRET_KEY_PREVIOUS`.
- **A deviation for the owner:** issue 31 says "kept encrypted"; this derives instead.
- Rejected: a stored encrypted password (a new dependency for no gain); a shared role with row
  security (round 6: no session setting may decide the tenant).
