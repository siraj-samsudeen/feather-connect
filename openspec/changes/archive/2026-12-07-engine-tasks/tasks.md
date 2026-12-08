## 1. First-time setup — only what this change adds to `acceptance-tests/`

- [x] 1.1 The workers page object and `support/engine_work.py` learn: a flow of the test package that sends its dataset to one or two routes whose destination writes each record it gets to a folder (and can refuse every block with a `Fail`, or record what environment it sees); a dataset that may not be empty; a run of a flow queued with its plan task (`queue-run`, through a test helper on the store, as the scheduler doesn't exist yet); a run's state and why it failed; a dataset's versions and their counts; a route's deliveries and what its folder received; `fcon workers --json`'s waiting work per kind. The texts the steps rely on live in the page object

## 2. Step definitions — one task per pending step group; each = fails for the right reason → implement → passes → commit

### A run end to end

- [x] 2.1 running-work "A run's orders reach the warehouse": Given the flow sends the dataset to the route "warehouse"; a run of the flow is waiting; When the operator starts a worker; Then the run succeeds; the dataset has version 1 with 3 records added; the route received the 3 orders — red → green → commit
- [x] 2.2 running-work "The destination finds no database address": Given the route looks for the product's database address and secret key; Then the route received the 3 orders, recording that it found neither — red → green → commit

### Failing alone, failing the run

- [x] 2.3 running-work "The warehouse refuses the version and the run still succeeds": two routes, one refusing every block; Then the run succeeds; the delivery of version 1 to "warehouse" fails, saying why; "archive" received the 3 orders — red → green → commit
- [x] 2.4 running-work "An empty read fails the run": Given the source holds no orders; the dataset may not be empty; Then the run fails, saying the read returned nothing; the route received nothing — red → green → commit

### Seeing the waiting work

- [x] 2.5 running-work "A waiting run shows as planning to do": Given a run is waiting; no worker is running; When the operator looks at the list of workers; Then it says 1 piece of planning waits, and no reading, sealing or delivering — red → green → commit

## 3. What no scenario drives — each arrives with the inner test that needs it

- [x] 3.1 The claim (decision 1): a worker claims every kind; plan and seal tasks whatever it hosts, read and deliver tasks only of hosted versions
- [x] 3.2 A read kept under its task's id (decision 2): `start_read` takes the id; a read attempt cleans up what its own earlier attempt left open
- [x] 3.3 The plan task (decision 3): the run started at the claim; its read and seal of the slice "All" added and the plan ended done in one transaction; `Full()` complete, `Cursor()` changes-only, events no read; a sliced dataset fails the plan with a lasting error
- [x] 3.4 The seal task (decision 4): `sealing.seal_in` in the caller's transaction; the run's done reads sealed and the task ended done together, fenced (a lost lease rolls the seal back); an empty slice cleans the reads up and fails the task and the run; the time limit through `statement_timeout`
- [x] 3.5 Deliver tasks made with deliveries (decision 5): `add_delivery` of a waiting delivery and `ledger.move` to waiting or reversing add one (the route's flow and package version); a second is a no-op; a held one gets none until approved
- [x] 3.6 The host's `deliver` frame (decision 7): changes and outcomes as Arrow with hub columns; the host resolves the route's destination and settings, finds, writes or reverses, answers `outcomes` or `end`; secrets masked; a malformed answer breaks the protocol
- [x] 3.7 The supervisor's deliver conversation (`fcon_server.hosting.session.run_deliver`): one block per frame, outcomes checked against the block's change ids, answers recorded through the ledger, the attempt's lease kept alive while the host works
- [x] 3.8 The deliver task's ending (decision 6): each row of the table, the wait growing with the delivery's tries, a failed delivery of a retried task moved to waiting first, a crash ending the attempt and counted on the task (the third fails both), a lost lease writing nothing
- [x] 3.9 Time limits per kind (decision 8): worker settings for plan, seal and deliver beside the read's
- [x] 3.10 `fcon workers` (decision 1): the waiting work per kind in the service and the command (text and `--json`); unhosted versions of waiting reads and deliveries
- [x] 3.11 `fcon data deliver`'s help says the deliver task does this on workers (decision 9); #36's delivery scenarios still pass
- [x] 3.12 Logs: one line per plan, seal and deliver task ending, naming tenant, task, run and kind (and delivery and route), never a token, record or secret (tested)
- [x] 3.13 Docs: `docs/architecture.md` (the four kinds on workers), `docs/runbook.md` (waiting work per kind, a deliver task failed), `docs/requirements.md` § 7 rows of #82 (convention 18)
- [x] 3.14 `openspec validate engine-tasks --type change --strict` before archive: no errors; `--strict` only flags the fenced Gherkin scenarios as missing WHEN/THEN bullets, as for every main spec (spec-as-source)
