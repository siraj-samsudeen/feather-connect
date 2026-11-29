-- A block's added rows (stored-versions, design decision 12): sealing lists the rows of a records
-- block that were new to the dataset, beside its left-out rows, so a version's records can be
-- shown as added, changed or deleted without reading older versions. Expand-only: one column with
-- a default.
ALTER TABLE fcon.record_block ADD COLUMN added_rows integer[] NOT NULL DEFAULT '{}';
