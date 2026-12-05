-- A token belongs to a user and never acts above it (server-commands, design
-- decision 1: the owner's answer A on #57; ADR 0032). Expand-only: one
-- optional column, its reference and its index. Optional because a
-- development database may hold tokens made before; the lookup refuses a
-- token with no user like an unknown one.

ALTER TABLE fcon.api_token
    ADD COLUMN user_id uuid,
    ADD CONSTRAINT api_token_of_user FOREIGN KEY (tenant_id, user_id) REFERENCES fcon.user (tenant_id, id);

CREATE INDEX api_token_user ON fcon.api_token (tenant_id, user_id);
