-- Two references the ledger's services need (delivery-ledger, design
-- decisions 5 and 7). Expand-only: two optional columns, their foreign keys
-- and their indexes. A superseded delivery names the delivery that
-- superseded it; a set-aside record sent again names the delivery that
-- sends it, beside the one that set it aside.

ALTER TABLE fcon.delivery
    ADD COLUMN superseded_by_id uuid,
    ADD CONSTRAINT delivery_superseded_by FOREIGN KEY (tenant_id, superseded_by_id)
        REFERENCES fcon.delivery (tenant_id, id);

CREATE INDEX delivery_superseded_by_id ON fcon.delivery (tenant_id, superseded_by_id);

ALTER TABLE fcon.set_aside_record
    ADD COLUMN released_delivery_id uuid,
    ADD CONSTRAINT set_aside_record_released_as FOREIGN KEY (tenant_id, released_delivery_id)
        REFERENCES fcon.delivery (tenant_id, id);

CREATE INDEX set_aside_record_released ON fcon.set_aside_record (tenant_id, released_delivery_id);
