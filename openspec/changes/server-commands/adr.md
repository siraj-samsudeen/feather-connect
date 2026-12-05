## ADRs of this change

- `adr/0032-api-tokens-and-the-api.md` (proposed): server commands go through a JSON API under
  `/api/v1/`, every route behind one token check; tokens are rows of their own, made by an
  administrator on the server's machine, stored as SHA-256, with a role, the personal-data grant
  and an expiry. Design decisions 1, 2 and 4.
- `adr/0033-query-logins-and-views-per-tenant.md` (proposed): one login per tenant and database,
  its password derived from the secret key and a salt renewed at each upgrade, never stored (a
  deviation from "kept encrypted", for the owner); a schema of views per tenant outside `fcon`.
  Design decisions 7 and 8.
- `adr/0034-sqlglot-to-check-a-query.md` (proposed): sqlglot parses and checks a query; the SQL
  written back from the checked tree is what runs. Design decision 10.
