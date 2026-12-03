# 0030. The engine's exceptions: claiming across tenants, and its own moves without audit records

- Status: accepted
- Date: 2026-12-01
- Decision-makers: the project owner (accepted 3-Dec-2026)
- Decided in: issue #43, design decisions 2, 3 and 6

## Context and Problem Statement

The store scopes every statement to the context's tenant (ADR 0009, convention 11), every index
starts with the tenant (convention 14), and every write through the store's helpers leaves an
audit record (ADR 0014). A worker and the sweeper serve every tenant, so finding the next task is
a read across tenants. And the engine moves its rows often: a lease is renewed every 10 seconds
for each running task, and a fast-polling flow makes thousands of tasks a day.

## Considered Options

- Narrow exceptions for the engine: claiming and the sweeper's scans read across tenants through
  one store method that accepts only those statements, with the claim's index not led by the
  tenant; the engine's own moves are written without an audit record.
- A worker looping over the tenants, claiming in one tenant's context at a time.
- Every engine move written through the store's helpers, with its audit record.

## Decision Outcome

Chosen option: "narrow exceptions for the engine", because they keep the rules for everything
else and are small enough to test.

- **Across tenants.** Only the engine's claim and the sweeper's scans (expired leases, missed
  wakes, day runs to close) read across tenants, through one store method that refuses any other
  statement. A claim returns its task's tenant, and every later statement for that task runs in a
  context built from it: the tenant still comes from the job. The claim's index, over queued tasks
  only, is the one index not led by the tenant.
- **Without audit records.** The engine's own moves (claim, renew, finish, retry, wait, wake,
  reclaim, close) are fenced plain SQL in `fcon_server.engine`, which still sets `updated_at`,
  `updated_by` and the row version, except a renewal, which moves only the lease's end so that an
  operator's edit of a running task isn't refused as changed by someone else. So is the engine's
  own creation of work (the scheduler's runs, poll tasks, the reads and seal task a plan makes,
  deliver tasks), through a store insert
  that fills the who-and-when columns and writes no audit record; a run a person or an agent
  starts by hand is audited. Their record is the task's attempts (one append-only row per
  claim that ends with an outcome), its states and times, and the log. A person's or an agent's
  action on a run or task (cancel, retry) goes through the store's helpers, with its audit record.

### Consequences

- Good, because fair claiming works over every tenant in one query, and idle tenants cost nothing.
- Good, because the audit log keeps what people did, not one record per lease renewal.
- Bad, because a bug in the cross-tenant method could reach another tenant's tasks: a test shows
  it refuses any other statement, and a task of one tenant cannot be finished in another's
  context.
- Bad, because a write to the engine's tables outside `fcon_server.engine` would leave no record:
  the code review checks that only the engine writes them.
- Rejected: a worker looping over tenants, which still needs a cross-tenant list of tenants, costs
  a query per idle tenant each round and makes fairness a second loop; auditing every move, which
  fills the audit log with lease renewals no one reads.
