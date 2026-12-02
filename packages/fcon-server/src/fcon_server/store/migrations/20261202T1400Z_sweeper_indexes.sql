-- The sweeper's scans across tenants (engine-core design decision 2) each
-- get a partial index holding only the rows they look for, so a sweep costs
-- what there is to sweep, not every task or run ever made (review round 1).
-- Expand-only: three indexes. Each is led by the tenant, as convention 14
-- asks; the scans read the whole of their small index, whatever its key.

-- Claimed tasks, for the expired leases. The lease's end is left out of the
-- key so a renewal, which moves only that, can stay a HOT update, as record
-- state's updates do (ADR 0020). The claim's count of claimed tasks per flow
-- reads it too.
CREATE INDEX task_claimed ON fcon.task (tenant_id, flow_id) WHERE state = 'claimed';

-- Tasks waiting for a predecessor: the missed wakes of a task and of a run.
CREATE INDEX task_waiting_for_predecessor ON fcon.task (tenant_id, waits_for_task_id)
    WHERE state = 'waiting' AND waiting_reason = 'predecessor';

-- Running day's runs, for the day's runs to close.
CREATE INDEX run_day_running ON fcon.run (tenant_id, day) WHERE started_by = 'day' AND state = 'running';
