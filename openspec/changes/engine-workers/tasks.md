## 1. First-time setup — `acceptance-tests/` exists; only what this change adds

- [x] 1.1 A page object for workers: makes a package folder of the scenario's own from a small test package (a dataset whose source holds a given number of records, and switches to hang, crash, run slowly or report what environment it sees), records it in the catalog, starts `fcon worker --package <dir>` as a background process with a short time limit for the scenario, stops it (a stop signal) or kills it, runs `fcon workers --json`, creates a run with a read task of the dataset on a given version (through a test helper on the store, as the scheduler doesn't exist yet), and reads a task's state, counts and last error; the texts the steps rely on live in it
- [x] 1.2 The migration that only adds `fcon.worker` and the task's `host_crash_count` and read-count columns (design decisions 4, 6 and 7), arriving with the first test that needs it

## 2. Step definitions — one task per pending step group; each = fails for the right reason → implement → passes → commit

### Workers seen at work

- [x] 2.1 running-work: Given the package "orders" version "1.0" is in the catalog; When the operator starts a worker for the package "orders"; Then the list of workers shows one worker hosting "orders" version "1.0"; it was last heard from within the last half minute — red → green → commit
- [x] 2.2 running-work: Given a worker for the package "orders" is running; When the worker's process is killed without warning; Then half a minute later the list shows that worker as gone — red → green → commit
- [x] 2.3 running-work: the developer has changed the package's code without recording it; Then the worker does not start; it says the code of "orders" differs from version "1.0" in the catalog, and to record it first — red → green → commit

### Claiming what a worker hosts

- [x] 2.4 running-work: Given a read of the dataset "orders" is waiting to run on "orders" version "1.0"; the only worker running hosts "orders" version "2.0"; When the operator looks at the list of workers; Then it says no worker hosts "orders" version "1.0"; the read is still waiting — red → green → commit

### Running a read

- [x] 2.5 running-work: Given the source of the dataset "orders" holds 3 orders; Then the read ends done, having read 3 records; the 3 records are stored, ready to be sealed — red → green → commit
- [x] 2.6 running-work: Given a worker hosts "orders" version "1.0" and "orders" version "2.0"; a read is waiting on each version; Then each read ends done, read by the code of its own version — red → green → commit
- [x] 2.7 running-work: Given the read looks for the product's database address and secret key; Then the read ends done, recording that it found neither — red → green → commit

### Failing packages

- [x] 2.8 running-work: Given a worker hosts "orders" and "invoices"; the read of "orders" hangs; When the read passes its time limit; Then the read of "orders" is stopped, to be tried again later; a read of "invoices" on the same worker ends done — red → green → commit
- [x] 2.9 running-work: Given the read crashes its package every time; When the worker has tried it three times; Then the read is failed, saying its package crashed three times; the worker goes on taking other work — red → green → commit

### Stopping

- [x] 2.10 running-work: Given a worker is part way through a slow read; another read is waiting; When the operator asks the worker to stop; Then the read it was doing ends done; the waiting read is still waiting; the worker is no longer listed — red → green → commit
- [x] 2.11 deployment: When the operator starts the standard setup on one machine; Then the list of workers shows one worker, last heard from moments ago (a `worker` service in `deploy/compose.yaml`) — red → green → commit

## 3. What no scenario drives — each arrives with the inner test that needs it

- [x] 3.1 The host protocol (design decision 1): #53's boundary, merged from `main`; the first version's own protocol removed
- [x] 3.2 The host's environment from an allow-list (decision 2), per operating system
- [x] 3.3 The supervisor (decision 3): tasks at once (`FCON_WORKER_TASKS`), renewal every 10 s, a failed renewal retried, the kill at 20 s after the last good renewal giving the task up without a write, the time limit per kind (a read still moving its cursor spends no try), the cancel flag ending the task cancelled after the current block, attempts written through the engine
- [x] 3.4 Crashes (decision 4): counted on the task, retry under three, fail at three, cleared by an operator's retry; other tasks of the same host end as retries without a crash
- [x] 3.5 The claim filtered by hosted (package, version) pairs and by kind (decision 5); a host started on demand, kept while an unfinished task names it, restarted after a growing pause when it fails to start, shown as failing (R2.18)
- [x] 3.6 Heartbeats (decision 6): every 10 s by the database's clock, the hosts (package and version), `stopped_at` on a clean stop, old rows removed at a worker's start; the listing's "gone" and "no worker hosts" in the service the workers page will call
- [x] 3.7 Fenced read blocks (decision 7): `Read.add_block`'s fence, a zombie's block rolled back (two connections), the read's counts on the task in `finish`'s transaction
- [x] 3.8 Logs under `fcon.worker` naming tenant, worker, task, run and package version, never a token (tested)
- [x] 3.9 Docs: `docs/architecture.md` (workers and hosts), `docs/deploy.md` (the worker service; no secret key in a readable file), `docs/runbook.md` (a worker gone, a version no worker hosts, a host failing); no ADR of its own (design decision 1)
- [x] 3.10 `openspec validate engine-workers --type change --strict` before archive: no errors; `--strict` only flags the fenced Gherkin scenarios as missing WHEN/THEN bullets, as it does for all 11 main specs (spec-as-source)
