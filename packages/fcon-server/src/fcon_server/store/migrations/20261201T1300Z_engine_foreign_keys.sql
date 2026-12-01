-- The engine's references to flows and partitions get their foreign keys
-- (engine-core task 1.5): the catalog (#34) and the stored data (#35) merged
-- while the engine was built. Expand-only: three constraints, whose columns
-- are indexed already. The delivery reference waits for #36.

ALTER TABLE fcon.run
    ADD CONSTRAINT run_of_flow FOREIGN KEY (tenant_id, flow_id) REFERENCES fcon.catalog_entry (tenant_id, id);

ALTER TABLE fcon.task
    ADD CONSTRAINT task_of_flow FOREIGN KEY (tenant_id, flow_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    ADD CONSTRAINT task_of_partition FOREIGN KEY (tenant_id, partition_id) REFERENCES fcon.partition (tenant_id, id);
