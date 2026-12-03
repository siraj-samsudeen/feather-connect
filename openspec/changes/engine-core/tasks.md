No scenarios in this change (proposal, Capabilities): every task below is pinned by inner tests,
pytest against a real Postgres, marked as needing the database (convention 8), each in a tenant
of its own. A race is a test with two connections. Ordered as #42 round 3's build order says:
the unique indexes and the claim count first.

## 1. Tables and the unique indexes

- [x] 1.1 One migration that only adds `fcon.run`, `fcon.task` and `fcon.task_attempt` (design decision 4): kinds and states as text with a `CHECK`; a `CHECK` per kind on which reference columns are set; references carry the tenant, are indexed, and have no foreign key; the table descriptions in `store/tables.py`, checked against the database
- [x] 1.2 One open task per delivery: a second queued, claimed or waiting task for a delivery is refused; one after the first is done, failed or cancelled goes in
- [x] 1.3 One open seal task per partition, over queued and waiting: asking for a second returns the open one (`ON CONFLICT DO NOTHING`)
- [x] 1.4 The run keys: a second scheduled run for one flow and time, or a second day's run for one flow and day, creates nothing; readiness and hand-started runs have their own keys; poll tasks are unique by flow and interval time
- [x] 1.5 (added) Foreign keys now that main has them: fcon.run.flow_id and fcon.task.flow_id to fcon.catalog_entry, fcon.task.partition_id to fcon.partition, each (tenant_id, …); the delivery key stays with #36

## 2. Claiming

- [x] 2.1 The store's cross-tenant method accepts only the engine's claim and the sweeper's scans, and refuses any other statement (design decision 2)
- [x] 2.2 Claim a queued task whose "not before" has passed: claimed, a new token, claim count plus one, the lease's end by the database's clock (decision 7); returns the task with its tenant
- [x] 2.3 A task whose "not before" lies ahead, a waiting task and a claimed task are never claimed; the claim never takes over a claimed row
- [x] 2.4 Race: two connections claim at once, each gets a different task, never the same
- [x] 2.5 Fair claiming (decision 6): with flow A holding many old tasks and flow B one newer task, two claims take one of each; a flow at its cap is skipped; high priority is taken first; a waiting task holds no slot
- [x] 2.6 A task waiting for its predecessor is not claimable until the predecessor is done

## 3. Renewing and fencing

- [x] 3.1 Renew with the current token moves the lease's end; with a stale token it raises, and changes nothing
- [x] 3.2 Renew reports a cancel flag set on the task, so the supervisor can stop at a block boundary
- [x] 3.3 Race: a zombie's `finish` after the task was reclaimed and claimed again raises, and an effect written in the same transaction is rolled back
  - [x] 3.3.1 (added) inner: a `finish` with the current token marks the task done (the rest of `finish` is task 4.1)

## 4. Ending an attempt

- [x] 4.0 (added) The engine's own creation of runs and tasks writes no audit record (decision 3, ADR 0030); a run started by hand is audited
- [x] 4.1 `finish` in the caller's transaction: the task done, an attempt row with its outcome, the claim count cleared
- [x] 4.2 `retry` for a passing error: back to queued, one try spent, "not before" from the growing, randomised wait, a "retry after" honoured up to its cap; at the last try the task fails instead
- [x] 4.3 `fail` for a lasting error, or a host crash counted against the task the third time: failed, with its attempt row
- [x] 4.4 `wait` with a reason (and the task waited for, if any): waiting, no try spent, no attempt row; `wake` moves it to queued, and does nothing to a task no longer waiting
  - [x] 4.4.1 (added) inner: a wait clears the claim count — a wait is a recorded end of the claim, so a task that waits several times and then crashes once is not failed by the reclaim
- [x] 4.5 Every move refuses a state the table of #42 round 3 doesn't allow (for example done to queued) with the store's error
- [x] 4.6 The settings value with #42's defaults (6 tries over about 30 minutes, a 30 s lease renewed every 10 s); every operation takes it from its caller

## 5. Cancelling and an operator's retry

- [x] 5.1 Cancel a queued or waiting task at once; a claimed task gets its flag and is cancelled by the worker's `finish` as cancelled
- [x] 5.2 An operator's retry requeues a failed deliver task, or a failed seal task of a day's run still open, and is refused for any other; both cancel and retry go through the store's helpers with their audit record (decision 3)

## 6. Runs

- [x] 6.1 Create a run: queued, or skipped with its reason and no tasks; a day's run created running
- [x] 6.2 A run goes queued to running at its first plan claim
- [x] 6.3 The run finishes in the transaction that makes its last plan, read or seal task terminal: succeeded, or failed if one failed; a failed run is final; deliver tasks don't hold it open
- [x] 6.4 Race (decision 5): two last reads end at once in two connections, and the run is finished exactly once
- [x] 6.5 Overlap queue: a run waiting behind another has its plan task waiting; finishing the earlier run wakes it
- [x] 6.6 Cancel a run: its plan, read and seal tasks cancelled, its deliver tasks untouched; never a readiness, hand-started or day's run by overlap
- [x] 6.7 A day's run: a failed task inside it doesn't end it; it closes after its day ends in the flow's time zone and its seal tasks are done, failed if any task failed

## 7. The seal task's barrier

- [x] 7.1 A seal task becomes claimable only when every read of its run is terminal
- [x] 7.2 It is told which reads are done and whether any failed, so the sealing interface (#35) seals the done ones and decides deletes only if none failed

## 8. The sweeper

- [x] 8.1 Reclaim an expired lease: back to queued, the claim count kept, one log line; at three claims with no recorded outcome the task fails
- [x] 8.2 Catch a missed wake: a task whose predecessor is done, a queued run whose predecessor finished
- [x] 8.3 Close the day's runs whose day has ended and whose seal tasks are done
- [x] 8.4 Every job is safe to run twice, and runs across tenants; its log lines name the tenant, run, task and kind, never a token

## 9. Docs

- [x] 9.1 `docs/architecture.md`: the engine and its three tables
- [x] 9.2 `docs/requirements.md`: D-03 settled by ADR 0028
- [x] 9.3 `AGENTS.md` § Project: conventions 11, 12 and 14 point at their exceptions (ADRs 0029, 0030)
- [x] 9.4 #36 told, on its issue, the foreign key it owes the engine's tables (#34 and #35 merged first, so this change added theirs, task 1.5); hand-over notes on #45 and #44

## R1. Review round 1

- [x] R1.1 (added, review round 1) A run's end wakes the plan task queued behind it only while that task still waits: one cancelled or claimed meanwhile is left as it is
- [x] R1.2 (added, review round 1) A plan, read or seal task is added only to a queued or running run, locked first; one of a run that has ended is refused with `StateMoveError`, so a plan finishing after its run was cancelled adds no work
- [x] R1.3 (added, review round 1) A lease's renewal moves only its end: no new row version, so an operator's cancel at the version read before it applies
- [x] R1.4 (added, review round 1) A cancelled seal task no longer holds a day's run open; a failed one still does (an open question with the owner)
- [x] R1.5 (added, review round 1) The reclaim ends a task whose cancel was asked for as cancelled, never back in the queue, and finishes its run as for any other ending
- [x] R1.6 (added, review round 1) One row the sweeper can't write (a database refusal, a time zone Python doesn't know) is logged with its tenant, run, task and kind, and the sweep goes on to the next
- [x] R1.7 (added, review round 1) Each of the sweeper's scans reads a partial index of its own rows (claimed tasks, tasks waiting for a predecessor, running day's runs), added by a new migration
- [x] R1.8 (added, review round 1) A claimed task's repr never shows its token

## A. The owner's answers on #43 (3-Dec-2026)

- [x] A.1 A run whose tasks all ended, some cancelled, none failed, succeeds if one is done; all cancelled, it ends cancelled
- [x] A.2 An operator's retry by hand starts the task's tries again
- [x] A.3 A day's run closes after its day once no seal task is open (failed counts as ended), failed only for a failed plan, read or seal task (replaces R1.4's open question)
- [x] A.4 An operator never cancels a day's run

## R2. Review round 2 (Sonnet, 3-Dec-2026)

- [x] R2.1 A queued run whose plan task is cancelled (or fails) before it starts ends, instead of staying queued; only a running run's end wakes the run behind it
- [x] R2.2 An operator's retry also clears the claim count and the cancel flag, so the task starts clean
