-- API tokens (server-commands, design decision 1; ADR 0032). Expand-only: one
-- new table. The rules on names, roles and expiry live in
-- fcon_server.users.tokens; the checks here only keep a bug from storing what
-- those rules refuse.

-- Rows change: revoking sets revoked_at; a token is never deleted. The caller
-- holds the token; only its SHA-256 is kept here, looked up on every request.
-- No token carries the administrator's role.
CREATE TABLE fcon.api_token (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    name text COLLATE pg_c_utf8 NOT NULL CONSTRAINT api_token_name_rule CHECK (name ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
    role text NOT NULL CONSTRAINT api_token_role CHECK (role IN ('viewer', 'operator', 'developer')),
    is_personal_data_allowed boolean NOT NULL,
    token_hash text COLLATE pg_c_utf8 NOT NULL,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT api_token_name_unique UNIQUE (tenant_id, name),
    CONSTRAINT api_token_hash_unique UNIQUE (tenant_id, token_hash)
);
