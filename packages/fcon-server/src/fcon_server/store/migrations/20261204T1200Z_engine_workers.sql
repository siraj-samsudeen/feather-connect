-- Workers and what the engine-workers change adds to tasks (engine-workers,
-- design decisions 4, 6 and 7; ADR 0031). Expand-only: one new table, and
-- three nullable columns and one with a default on fcon.task.

-- Rows change: one per `fcon worker` started, in the tenant it starts in.
-- Its heartbeat moves only last_heard_at and hosts, by the database's clock
-- (ADR 0029), without an audit record or a new row version, as a lease's
-- renewal does; a clean stop sets stopped_at the same way. hosts is a JSON
-- list of {"package", "version"}: the package versions the worker hosts.
CREATE TABLE fcon.worker (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    code_version text NOT NULL,
    hosts jsonb NOT NULL,
    started_at timestamptz NOT NULL,
    last_heard_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    stopped_at timestamptz,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id)
);

-- The list of workers and its "gone": workers not stopped, by when last heard.
CREATE INDEX worker_last_heard_at ON fcon.worker (tenant_id, last_heard_at) WHERE stopped_at IS NULL;

-- A host's crashes while running the task (decision 4), and a read's counts,
-- written in the transaction that ends it (decision 7).
ALTER TABLE fcon.task
    ADD COLUMN host_crash_count integer NOT NULL DEFAULT 0
        CONSTRAINT task_host_crash_count CHECK (host_crash_count >= 0),
    ADD COLUMN records_read bigint,
    ADD COLUMN records_unchanged bigint,
    ADD COLUMN records_candidate bigint;
