-- What the ledger's services keep beside the first tables (delivery-ledger,
-- design decisions 5 and 7; the adversarial reviews, rounds 2 and 3).
-- Expand-only: optional columns or ones with a default, their foreign keys
-- and indexes, and one fixed set widened.
--
-- A delivery: the delivery that superseded it; the attempt its tries count
-- from, set by every move to waiting or reversing; a state delivery's block
-- count, kept at its first attempt; its own snapshot pin, which is let go
-- when it reaches a final state (the pin's row is then removed); and when it
-- was last applied, which says which delivery of a slice may be reversed.
ALTER TABLE fcon.delivery
    ADD COLUMN superseded_by_id uuid,
    ADD COLUMN applied_at timestamptz,
    ADD COLUMN tries_from_attempt integer NOT NULL DEFAULT 1,
    ADD COLUMN block_count integer,
    ADD COLUMN pin_id uuid,
    ADD CONSTRAINT delivery_superseded_by FOREIGN KEY (tenant_id, superseded_by_id)
        REFERENCES fcon.delivery (tenant_id, id),
    ADD CONSTRAINT delivery_pin FOREIGN KEY (tenant_id, pin_id)
        REFERENCES fcon.snapshot_pin (tenant_id, id) ON DELETE SET NULL (pin_id);

CREATE INDEX delivery_superseded_by_id ON fcon.delivery (tenant_id, superseded_by_id);
CREATE INDEX delivery_pin_id ON fcon.delivery (tenant_id, pin_id);

-- The backstop holds over deliveries still to finish only (round 4): a route
-- restarted twice at one commit, its first start skipped, gets a second.
DROP INDEX fcon.delivery_one_state_per_commit;
CREATE UNIQUE INDEX delivery_one_state_per_commit ON fcon.delivery (tenant_id, route_id, partition_id, commit_number, kind)
    WHERE kind IN ('starting', 'catch_up', 'moved_out') AND state IN ('waiting', 'held', 'applying', 'failed', 'reversing');

-- A set-aside record sent again names the delivery that sends it, beside the
-- one that set it aside.
ALTER TABLE fcon.set_aside_record
    ADD COLUMN released_delivery_id uuid,
    ADD CONSTRAINT set_aside_record_released_as FOREIGN KEY (tenant_id, released_delivery_id)
        REFERENCES fcon.delivery (tenant_id, id);

CREATE INDEX set_aside_record_released ON fcon.set_aside_record (tenant_id, released_delivery_id);

-- A cross-reference of a delete is kept, marked deleted, so a late older
-- change never brings the record back; it keeps the value its last delivery
-- replaced, which reversing that delivery puts back.
ALTER TABLE fcon.cross_reference
    ADD COLUMN is_deleted boolean NOT NULL DEFAULT false,
    ADD COLUMN prev_dest_id text,
    ADD COLUMN prev_applied_commit bigint,
    ADD COLUMN prev_delivery_id uuid,
    ADD COLUMN prev_is_deleted boolean,
    ADD CONSTRAINT cross_reference_prev_delivery FOREIGN KEY (tenant_id, prev_delivery_id)
        REFERENCES fcon.delivery (tenant_id, id);

CREATE INDEX cross_reference_prev_delivery ON fcon.cross_reference (tenant_id, prev_delivery_id);

-- A hold whose delivery left held other than by a decision is withdrawn.
ALTER TABLE fcon.hold
    DROP CONSTRAINT hold_state,
    ADD CONSTRAINT hold_state CHECK (state IN ('waiting', 'approved', 'rejected', 'withdrawn'));

-- A waiting record a skipped released delivery carried is set aside as
-- skipped (round 10).
ALTER TABLE fcon.set_aside_record
    DROP CONSTRAINT set_aside_record_reason_kind,
    ADD CONSTRAINT set_aside_record_reason_kind CHECK (
        reason_kind IN ('invalid', 'transform_error', 'refused', 'parent_missing', 'rejected', 'fetch_failed', 'skipped')
    );

-- A route holds at most one open set-aside row per key (round 12); a record
-- with no route counts as one route of its own.
CREATE UNIQUE INDEX set_aside_record_one_open ON fcon.set_aside_record
    (tenant_id, coalesce(route_id, '00000000-0000-0000-0000-000000000000'::uuid), key)
    WHERE state = 'open';
