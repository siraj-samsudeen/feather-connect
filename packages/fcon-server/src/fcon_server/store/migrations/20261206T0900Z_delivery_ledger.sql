-- The delivery ledger (delivery-ledger, design § Tables; ADRs 0033 and 0034).
-- Expand-only: nine new tables, the deliver task's foreign key on its
-- delivery (owed by the engine's tables) and the API token's approver grant,
-- a column with a default. The rules on moves, order and holds live in
-- fcon_server.delivery; the checks here only keep a bug from storing what
-- those rules refuse.

-- Rows only added: a route's starting point, the dataset's last commit when
-- the route was added or switched on again (decision 6).
CREATE TABLE fcon.route_start (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    route_id uuid NOT NULL,
    dataset_id uuid NOT NULL,
    as_of_commit bigint NOT NULL,
    reason text NOT NULL CONSTRAINT route_start_reason CHECK (reason IN ('added', 'restarted')),
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT route_start_of_route FOREIGN KEY (tenant_id, route_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT route_start_of_dataset FOREIGN KEY (tenant_id, dataset_id) REFERENCES fcon.catalog_entry (tenant_id, id)
);

CREATE INDEX route_start_route ON fcon.route_start (tenant_id, route_id);
CREATE INDEX route_start_dataset ON fcon.route_start (tenant_id, dataset_id);

-- Rows change: one delivery of a route, slice and commit, sending its
-- version's changes or the slice's state as of its commit (decision 1), in
-- the states of issue 31 round 3 (decision 5). The counts are added to as
-- each block is done (decision 4). The hold that holds a delivery names it.
-- What a delivery waits behind is computed when shown, never stored.
CREATE TABLE fcon.delivery (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    route_id uuid NOT NULL,
    dataset_id uuid NOT NULL,
    partition_id uuid NOT NULL,
    version_id uuid,
    commit_number bigint NOT NULL,
    kind text NOT NULL CONSTRAINT delivery_kind
        CHECK (kind IN ('live', 'starting', 'catch_up', 'moved_out', 'replay', 'released')),
    content text NOT NULL CONSTRAINT delivery_content CHECK (content IN ('changes', 'state', 'records')),
    state text NOT NULL CONSTRAINT delivery_state CHECK (
        state IN (
            'waiting', 'applying', 'applied', 'failed', 'held', 'skipped', 'superseded', 'reversing', 'reversed',
            'lost'
        )
    ),
    reason text,
    replay_of_id uuid,
    package_version_id uuid,
    block_size integer CONSTRAINT delivery_block_size CHECK (block_size > 0),
    applied bigint NOT NULL DEFAULT 0,
    already_current bigint NOT NULL DEFAULT 0,
    refused bigint NOT NULL DEFAULT 0,
    set_aside bigint NOT NULL DEFAULT 0,
    waiting_for_approval bigint NOT NULL DEFAULT 0,
    waiting_for_parent bigint NOT NULL DEFAULT 0,
    replaced bigint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT delivery_of_route FOREIGN KEY (tenant_id, route_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT delivery_of_dataset FOREIGN KEY (tenant_id, dataset_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT delivery_of_partition FOREIGN KEY (tenant_id, partition_id) REFERENCES fcon.partition (tenant_id, id),
    CONSTRAINT delivery_of_version FOREIGN KEY (tenant_id, version_id) REFERENCES fcon.version (tenant_id, id),
    CONSTRAINT delivery_replay_of FOREIGN KEY (tenant_id, replay_of_id) REFERENCES fcon.delivery (tenant_id, id),
    CONSTRAINT delivery_of_package_version FOREIGN KEY (tenant_id, package_version_id)
        REFERENCES fcon.package_version (tenant_id, id),
    CONSTRAINT delivery_changes_of_version CHECK (content <> 'changes' OR version_id IS NOT NULL)
);

-- One live delivery per route and version: a seal's ON CONFLICT DO NOTHING.
CREATE UNIQUE INDEX delivery_live ON fcon.delivery (tenant_id, route_id, version_id) WHERE kind = 'live';
-- A backstop: one starting, catch-up or moved-out delivery of a route and slice per commit.
CREATE UNIQUE INDEX delivery_one_state_per_commit ON fcon.delivery (tenant_id, route_id, partition_id, commit_number, kind)
    WHERE kind IN ('starting', 'catch_up', 'moved_out');
-- Order: per route and slice, by commit number, ties by id (decision 3). Also the route's index.
CREATE INDEX delivery_order ON fcon.delivery (tenant_id, route_id, partition_id, commit_number);
CREATE INDEX delivery_dataset ON fcon.delivery (tenant_id, dataset_id);
CREATE INDEX delivery_partition ON fcon.delivery (tenant_id, partition_id);
CREATE INDEX delivery_version ON fcon.delivery (tenant_id, version_id);
CREATE INDEX delivery_replay_of_id ON fcon.delivery (tenant_id, replay_of_id);
CREATE INDEX delivery_package_version ON fcon.delivery (tenant_id, package_version_id);

-- Rows change: one try at a delivery, inserted running by its start, ended
-- with its outcome; the error's message is cleaned of secrets. A running
-- attempt holds a lease on the database's clock (ADR 0029), renewed with each
-- block, and names the block it started sending, committed before the
-- destination is called (the design's adversarial review, points 1 and 2).
CREATE TABLE fcon.delivery_attempt (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    delivery_id uuid NOT NULL,
    number integer NOT NULL,
    state text NOT NULL
        CONSTRAINT delivery_attempt_state CHECK (state IN ('running', 'succeeded', 'retried', 'failed', 'crashed')),
    error_kind text CONSTRAINT delivery_attempt_error_kind CHECK (error_kind IN ('passing', 'lasting')),
    error_message text,
    block_started integer,
    lease_ends_at timestamptz,
    started_at timestamptz NOT NULL,
    ended_at timestamptz,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT delivery_attempt_of_delivery FOREIGN KEY (tenant_id, delivery_id)
        REFERENCES fcon.delivery (tenant_id, id),
    -- Also the index on the delivery.
    CONSTRAINT delivery_attempt_number_unique UNIQUE (tenant_id, delivery_id, number),
    CONSTRAINT delivery_attempt_ended CHECK ((state = 'running') = (ended_at IS NULL))
);

-- Rows only added: a block of a delivery the destination answered for, marked
-- done once (ON CONFLICT DO NOTHING), with the key it was sent under.
CREATE TABLE fcon.delivery_block (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    delivery_id uuid NOT NULL,
    number integer NOT NULL,
    idempotency_key text COLLATE pg_c_utf8 NOT NULL,
    attempt_id uuid,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT delivery_block_of_delivery FOREIGN KEY (tenant_id, delivery_id) REFERENCES fcon.delivery (tenant_id, id),
    CONSTRAINT delivery_block_of_attempt FOREIGN KEY (tenant_id, attempt_id)
        REFERENCES fcon.delivery_attempt (tenant_id, id),
    -- Also the index on the delivery.
    CONSTRAINT delivery_block_number_unique UNIQUE (tenant_id, delivery_id, number)
);

CREATE INDEX delivery_block_attempt ON fcon.delivery_block (tenant_id, attempt_id);

-- Rows only added, written in bulk (ADR 0022): per attempt and block, what was
-- sent and what the destination answered for each change, as one zstd
-- Parquet file, one day per partition like the record blocks (ADR 0023); the
-- upgrade makes the days ahead. No default partition.
CREATE TABLE fcon.delivery_answer (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    attempt_id uuid NOT NULL,
    delivery_id uuid NOT NULL,
    block_number integer NOT NULL,
    row_count integer NOT NULL,
    data bytea NOT NULL,
    PRIMARY KEY (tenant_id, id, created_at),
    CONSTRAINT delivery_answer_of_attempt FOREIGN KEY (tenant_id, attempt_id)
        REFERENCES fcon.delivery_attempt (tenant_id, id),
    CONSTRAINT delivery_answer_of_delivery FOREIGN KEY (tenant_id, delivery_id)
        REFERENCES fcon.delivery (tenant_id, id)
) PARTITION BY RANGE (created_at);

CREATE INDEX delivery_answer_delivery ON fcon.delivery_answer (tenant_id, delivery_id, block_number);
CREATE INDEX delivery_answer_attempt ON fcon.delivery_answer (tenant_id, attempt_id);

-- Rows change: a record's id at a route's destination, per change_id (its key
-- and piece); none for a destination that gives none (decision 9). An
-- operator's correction goes through the store, so the audit log keeps it.
-- applied_commit keeps a late delivery from overwriting newer data.
CREATE TABLE fcon.cross_reference (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    route_id uuid NOT NULL,
    dataset_id uuid NOT NULL,
    key text COLLATE pg_c_utf8 NOT NULL,
    change_id text COLLATE pg_c_utf8 NOT NULL,
    destination_id text,
    delivery_id uuid NOT NULL,
    applied_commit bigint NOT NULL,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT cross_reference_of_route FOREIGN KEY (tenant_id, route_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT cross_reference_of_dataset FOREIGN KEY (tenant_id, dataset_id)
        REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT cross_reference_of_delivery FOREIGN KEY (tenant_id, delivery_id)
        REFERENCES fcon.delivery (tenant_id, id),
    -- Also the index on the route.
    CONSTRAINT cross_reference_change_unique UNIQUE (tenant_id, route_id, change_id)
);

CREATE INDEX cross_reference_key ON fcon.cross_reference (tenant_id, route_id, key);
CREATE INDEX cross_reference_dataset ON fcon.cross_reference (tenant_id, dataset_id);
CREATE INDEX cross_reference_delivery ON fcon.cross_reference (tenant_id, delivery_id);

-- Rows change: a hold, waiting until a caller with the approver grant
-- approves or rejects it (decision 7). A delivery's hold names its delivery;
-- a shape change's, reserved for R3.14, names its dataset alone.
CREATE TABLE fcon.hold (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    kind text NOT NULL CONSTRAINT hold_kind CHECK (kind IN ('delivery', 'records', 'shape_change')),
    route_id uuid,
    dataset_id uuid NOT NULL,
    delivery_id uuid,
    state text NOT NULL CONSTRAINT hold_state CHECK (state IN ('waiting', 'approved', 'rejected')),
    decided_by text,
    decided_at timestamptz,
    reason text,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT hold_of_route FOREIGN KEY (tenant_id, route_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT hold_of_dataset FOREIGN KEY (tenant_id, dataset_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT hold_of_delivery FOREIGN KEY (tenant_id, delivery_id) REFERENCES fcon.delivery (tenant_id, id),
    CONSTRAINT hold_names_its_delivery CHECK (kind = 'shape_change' OR (route_id IS NOT NULL AND delivery_id IS NOT NULL)),
    CONSTRAINT hold_decided CHECK ((state = 'waiting') = (decided_at IS NULL))
);

CREATE INDEX hold_route ON fcon.hold (tenant_id, route_id);
CREATE INDEX hold_dataset ON fcon.hold (tenant_id, dataset_id);
CREATE INDEX hold_delivery ON fcon.hold (tenant_id, delivery_id);
-- The holds waiting to be decided, the list an approver reads.
CREATE INDEX hold_waiting ON fcon.hold (tenant_id, created_at) WHERE state = 'waiting';

-- Rows change: a record set aside, pointing to its version, block and row,
-- never a copy; for every route when set aside at read (decision 7).
CREATE TABLE fcon.set_aside_record (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    dataset_id uuid NOT NULL,
    route_id uuid,
    version_id uuid,
    block_number integer NOT NULL,
    row_index integer NOT NULL,
    key text COLLATE pg_c_utf8 NOT NULL,
    reason_kind text NOT NULL CONSTRAINT set_aside_record_reason_kind CHECK (
        reason_kind IN ('invalid', 'transform_error', 'refused', 'parent_missing', 'rejected', 'fetch_failed')
    ),
    reason text NOT NULL,
    state text NOT NULL
        CONSTRAINT set_aside_record_state CHECK (state IN ('open', 'retrying', 'resolved', 'dismissed', 'replaced')),
    delivery_id uuid,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT set_aside_record_of_dataset FOREIGN KEY (tenant_id, dataset_id)
        REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT set_aside_record_of_route FOREIGN KEY (tenant_id, route_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT set_aside_record_of_version FOREIGN KEY (tenant_id, version_id) REFERENCES fcon.version (tenant_id, id),
    CONSTRAINT set_aside_record_of_delivery FOREIGN KEY (tenant_id, delivery_id)
        REFERENCES fcon.delivery (tenant_id, id)
);

CREATE INDEX set_aside_record_dataset ON fcon.set_aside_record (tenant_id, dataset_id, key);
CREATE INDEX set_aside_record_route ON fcon.set_aside_record (tenant_id, route_id, key);
CREATE INDEX set_aside_record_version ON fcon.set_aside_record (tenant_id, version_id);
CREATE INDEX set_aside_record_delivery ON fcon.set_aside_record (tenant_id, delivery_id);

-- Rows change: a record taken out of its delivery, waiting for approval (its
-- hold) or for its parent on the parent's route (decision 8).
CREATE TABLE fcon.waiting_record (
    tenant_id text COLLATE pg_c_utf8 NOT NULL REFERENCES fcon.tenant (tenant_id),
    id uuid NOT NULL,
    route_id uuid NOT NULL,
    delivery_id uuid NOT NULL,
    version_id uuid,
    block_number integer NOT NULL,
    row_index integer NOT NULL,
    key text COLLATE pg_c_utf8 NOT NULL,
    waits_for text NOT NULL CONSTRAINT waiting_record_waits_for CHECK (waits_for IN ('approval', 'parent')),
    hold_id uuid,
    parent_key text COLLATE pg_c_utf8,
    parent_route_id uuid,
    state text NOT NULL CONSTRAINT waiting_record_state
        CHECK (state IN ('waiting', 'released', 'set_aside', 'replaced', 'rejected')),
    released_delivery_id uuid,
    created_at timestamptz NOT NULL,
    created_by text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by text NOT NULL,
    row_version bigint NOT NULL,
    PRIMARY KEY (tenant_id, id),
    CONSTRAINT waiting_record_of_route FOREIGN KEY (tenant_id, route_id) REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT waiting_record_of_delivery FOREIGN KEY (tenant_id, delivery_id)
        REFERENCES fcon.delivery (tenant_id, id),
    CONSTRAINT waiting_record_of_version FOREIGN KEY (tenant_id, version_id) REFERENCES fcon.version (tenant_id, id),
    CONSTRAINT waiting_record_of_hold FOREIGN KEY (tenant_id, hold_id) REFERENCES fcon.hold (tenant_id, id),
    CONSTRAINT waiting_record_of_parent_route FOREIGN KEY (tenant_id, parent_route_id)
        REFERENCES fcon.catalog_entry (tenant_id, id),
    CONSTRAINT waiting_record_released_as FOREIGN KEY (tenant_id, released_delivery_id)
        REFERENCES fcon.delivery (tenant_id, id),
    CONSTRAINT waiting_record_waits_for_what CHECK (
        CASE waits_for
            WHEN 'approval' THEN hold_id IS NOT NULL
            ELSE parent_key IS NOT NULL AND parent_route_id IS NOT NULL
        END
    )
);

CREATE INDEX waiting_record_route ON fcon.waiting_record (tenant_id, route_id, key);
CREATE INDEX waiting_record_delivery ON fcon.waiting_record (tenant_id, delivery_id);
CREATE INDEX waiting_record_version ON fcon.waiting_record (tenant_id, version_id);
CREATE INDEX waiting_record_hold ON fcon.waiting_record (tenant_id, hold_id);
-- The children a parent's applied keys release.
CREATE INDEX waiting_record_parent ON fcon.waiting_record (tenant_id, parent_route_id, parent_key);
CREATE INDEX waiting_record_released ON fcon.waiting_record (tenant_id, released_delivery_id);

-- The deliver task's delivery, whose column is indexed already (the engine's
-- tables). NOT VALID: a development database may hold deliver tasks made
-- before deliveries existed; every new or changed task is checked.
ALTER TABLE fcon.task
    ADD CONSTRAINT task_of_delivery FOREIGN KEY (tenant_id, delivery_id) REFERENCES fcon.delivery (tenant_id, id)
    NOT VALID;

-- The approver grant on a token (decision 9): it decides holds only when its user has the grant too.
ALTER TABLE fcon.api_token ADD COLUMN is_hold_approver boolean NOT NULL DEFAULT false;
