## ADRs of this change

- `adr/0032-api-tokens-and-the-api.md` (proposed): server commands go through a JSON API under
  `/api/v1/`, every route behind one token check; tokens are rows of their own, made by an
  administrator on the server's machine, stored as SHA-256, with a role, the personal-data grant
  and an expiry. Design decisions 1, 2 and 4.

ADRs 0033 (query logins and views per tenant) and 0034 (sqlglot) were drafted here and moved to
issue 83 with `fcon query` (owner, 5-Dec-2026); they are numbered again when that change is built.
