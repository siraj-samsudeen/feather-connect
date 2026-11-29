-- A snapshot base keeps its own history (stored-versions, design decision 9): a replaced base
-- names the base that replaced it and at which commit, and a base no pin needs any more becomes
-- 'expired', its blocks removed and its row kept, so reading as of a commit it served fails naming
-- it. Expand-only: two optional columns, and the state check widened to allow 'expired' (every
-- state the running version writes is still allowed).
ALTER TABLE fcon.snapshot_base
    ADD COLUMN replaced_by_base_id uuid,
    ADD COLUMN replaced_at_commit bigint,
    ADD CONSTRAINT snapshot_base_replaced_by FOREIGN KEY (tenant_id, replaced_by_base_id)
        REFERENCES fcon.snapshot_base (tenant_id, id);

CREATE INDEX snapshot_base_replaced_by ON fcon.snapshot_base (tenant_id, replaced_by_base_id);

ALTER TABLE fcon.snapshot_base DROP CONSTRAINT snapshot_base_state;
ALTER TABLE fcon.snapshot_base ADD CONSTRAINT snapshot_base_state
    CHECK (state IN ('building', 'current', 'replaced', 'expired'));
