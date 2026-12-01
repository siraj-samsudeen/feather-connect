-- The engine's tables (engine-core, design decision 4; ADRs 0025 to 0027).
-- Expand-only: three new tables. Only fcon_server.engine writes them.
-- Flows, partitions and deliveries don't exist yet: their ids are kept with
-- the tenant and indexed, with no foreign key; #34, #35 and #36 add theirs.
-- Leases and "not before" are the database's clock (ADR 0026).

-- Rows change: a run goes queued -> running -> succeeded, failed or
-- cancelled, or queued -> skipped with its reason (#42 round 3). Each way of
-- starting has its own key columns.
CREATE TABLE fcon.run (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    flow_id uuid NOT NULL,
    started_by text NOT NULL
        CONSTRAINT run_started_by CHECK (started_by IN ('schedule', 'hand', 'readiness', 'backfill', 'day')),
    state text NOT NULL
        CONSTRAINT run_state CHECK (state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled', 'skipped')),
    skip_reason text,
    scheduled_at timestamptz,
    start_key text COLLATE pg_c_utf8,
    day date,
    time_zone text,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT run_skip_reason CHECK ((state = 'skipped') = (skip_reason IS NOT NULL)),
    -- A scheduled run is keyed by its time, a day's run by its day and time
    -- zone, a readiness firing or a run by hand by a key of its own.
    CONSTRAINT run_start CHECK (
        CASE started_by
            WHEN 'schedule' THEN scheduled_at IS NOT NULL AND start_key IS NULL AND day IS NULL AND time_zone IS NULL
            WHEN 'day' THEN day IS NOT NULL AND time_zone IS NOT NULL AND scheduled_at IS NULL AND start_key IS NULL
            WHEN 'backfill' THEN scheduled_at IS NULL AND start_key IS NULL AND day IS NULL AND time_zone IS NULL
            ELSE start_key IS NOT NULL AND scheduled_at IS NULL AND day IS NULL AND time_zone IS NULL
        END
    )
);

CREATE INDEX run_flow_id ON fcon.run (tenant_id, flow_id);
-- The run keys (#42 round 3): a start makes one run, whatever its state.
CREATE UNIQUE INDEX run_scheduled ON fcon.run (tenant_id, flow_id, scheduled_at) WHERE started_by = 'schedule';
CREATE UNIQUE INDEX run_day ON fcon.run (tenant_id, flow_id, day) WHERE started_by = 'day';
CREATE UNIQUE INDEX run_start_key ON fcon.run (tenant_id, flow_id, started_by, start_key)
    WHERE started_by IN ('readiness', 'hand');

-- Rows change: one table for the four kinds of task (decision 4). A task
-- goes queued -> claimed -> done, and back, waits or ends as #42 round 3's
-- table says; the claim token fences every write of the claim that holds it.
CREATE TABLE fcon.task (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    kind text NOT NULL CONSTRAINT task_kind CHECK (kind IN ('plan', 'read', 'seal', 'deliver')),
    state text NOT NULL
        CONSTRAINT task_state CHECK (state IN ('queued', 'claimed', 'waiting', 'done', 'failed', 'cancelled')),
    run_id uuid,
    flow_id uuid NOT NULL,
    package_version text NOT NULL,
    partition_id uuid,
    delivery_id uuid,
    interval_at timestamptz,
    priority text NOT NULL CONSTRAINT task_priority CHECK (priority IN ('high', 'normal', 'low')),
    not_before timestamptz NOT NULL DEFAULT statement_timestamp(),
    tries_spent integer NOT NULL DEFAULT 0 CONSTRAINT task_tries_spent CHECK (tries_spent >= 0),
    claim_count integer NOT NULL DEFAULT 0 CONSTRAINT task_claim_count CHECK (claim_count >= 0),
    claim_token uuid,
    lease_ends_at timestamptz,
    waiting_reason text
        CONSTRAINT task_waiting_reason CHECK (waiting_reason IN ('predecessor', 'hours', 'budget', 'parent')),
    waits_for_task_id uuid,
    is_cancel_requested boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT task_of_run FOREIGN KEY (tenant_id, run_id) REFERENCES fcon.run (tenant_id, id),
    CONSTRAINT task_waits_for FOREIGN KEY (tenant_id, waits_for_task_id) REFERENCES fcon.task (tenant_id, id),
    CONSTRAINT task_waiting CHECK ((state = 'waiting') = (waiting_reason IS NOT NULL)),
    CONSTRAINT task_claimed CHECK (state <> 'claimed' OR (claim_token IS NOT NULL AND lease_ends_at IS NOT NULL)),
    -- Which references each kind takes: a plan none; a read a partition or a
    -- poll's interval time, or neither; a seal its partition; a deliver its
    -- delivery, and a run only when it has one.
    CONSTRAINT task_references CHECK (
        CASE kind
            WHEN 'plan' THEN run_id IS NOT NULL AND partition_id IS NULL AND delivery_id IS NULL AND interval_at IS NULL
            WHEN 'read' THEN run_id IS NOT NULL AND delivery_id IS NULL
            WHEN 'seal' THEN run_id IS NOT NULL AND partition_id IS NOT NULL AND delivery_id IS NULL
                AND interval_at IS NULL
            ELSE delivery_id IS NOT NULL AND interval_at IS NULL
        END
    )
);

CREATE INDEX task_run_id ON fcon.task (tenant_id, run_id);
CREATE INDEX task_flow_id ON fcon.task (tenant_id, flow_id);
CREATE INDEX task_partition_id ON fcon.task (tenant_id, partition_id);
CREATE INDEX task_delivery_id ON fcon.task (tenant_id, delivery_id);
-- One open task per delivery (#42 round 3).
CREATE UNIQUE INDEX task_delivery_open ON fcon.task (tenant_id, delivery_id)
    WHERE state IN ('queued', 'claimed', 'waiting');
-- One open seal task per partition, over queued and waiting (#42 round 3).
CREATE UNIQUE INDEX task_seal_open ON fcon.task (tenant_id, partition_id)
    WHERE kind = 'seal' AND state IN ('queued', 'waiting');
-- Poll tasks inside a day's run, one per flow and interval time (#42 round 3).
CREATE UNIQUE INDEX task_poll ON fcon.task (tenant_id, flow_id, interval_at) WHERE interval_at IS NOT NULL;
CREATE INDEX task_waits_for_task_id ON fcon.task (tenant_id, waits_for_task_id);
-- The claim's index, across tenants: the one index not led by the tenant
-- (decision 6, ADR 0027).
CREATE INDEX task_claim ON fcon.task (priority, not_before) WHERE state = 'queued';

-- Rows only added: one per claim that ends with an outcome. A lost lease
-- writes none (#42 round 3).
CREATE TABLE fcon.task_attempt (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    task_id uuid NOT NULL,
    claim_token uuid NOT NULL,
    attempt integer NOT NULL,
    outcome text NOT NULL CONSTRAINT task_attempt_outcome CHECK (outcome IN ('done', 'retried', 'failed', 'cancelled')),
    error_class text CONSTRAINT task_attempt_error_class CHECK (error_class IN ('passing', 'lasting')),
    error_message text,
    started_at timestamptz NOT NULL,
    ended_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT task_attempt_of_task FOREIGN KEY (tenant_id, task_id) REFERENCES fcon.task (tenant_id, id)
);

CREATE INDEX task_attempt_task_id ON fcon.task_attempt (tenant_id, task_id);
