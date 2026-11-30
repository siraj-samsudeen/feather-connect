## 1. First-time setup — `acceptance-tests/` exists (issue 4); only what this change adds

- [ ] 1.1 A page object for a developer's flow tests: writes a project of the scenario's own (a flows module, a `conftest.py` turning the kit's plugin on, and a test file built from the scenario's words) into a folder of its own, runs pytest on it with the workspace's flow library, and keeps the exit code, the output and the JSON the test wrote; the texts the steps rely on live in it

## 2. The shared contract scenarios — written first, run against the in-memory engine

- [ ] 2.1 `fcon_sdk.testing.contract`: the scenarios over an engine factory, `CONTRACT_SCENARIOS`, `ContractBroken`; the SDK's test runs each against `MemoryEngine` (red until the engine exists)

## 3. Step definitions — one task per pending step; each = fails for the right reason → implement → passes → commit

### What a destination received

- [ ] 3.1 flow-testing: Given the developer's test gives the flow "orders-sync" the orders 1001 and 1002 from memory, sent to the destination "dw" (and its forms read whole each time, with a share deleted without approval) — red → green → commit
- [ ] 3.2 flow-testing: When the test runs the flow; And the test has run the flow once — red → green → commit
- [ ] 3.3 flow-testing: Then "dw" received orders 1001 and 1002; received order 1002 only; received nothing — red → green → commit

### Second runs and deletes

- [ ] 3.4 flow-testing: When the total of order 1002 changes and the test runs the flow again; When order 1002 is gone from the source and the test runs the flow again — red → green → commit
- [ ] 3.5 flow-testing: Then "dw" received a delete of order 1002; Then the delete of order 1002 waits for approval on "dw" — red → green → commit

### Faults

- [ ] 3.6 flow-testing: And "dw" refuses order 1002, because …; Then order 1002 is set aside on "dw", because … — red → green → commit
- [ ] 3.7 flow-testing: And "dw" asks twice to try again in 5 minutes; Then the ledger shows three attempts, each sending order 1001 with the same idempotency key; Then the test's clock moved on 10 minutes, with no real wait — red → green → commit
- [ ] 3.8 flow-testing: And "dw" fails for good, because …; Then the delivery to "dw" failed, because … — red → green → commit

### The connector kit

- [ ] 3.9 flow-testing: Given the developer's destination "crm" adds a new copy … / updates each record by its key — red → green → commit
- [ ] 3.10 flow-testing: When the connector kit crashes it halfway …; When the connector kit has it write order 1001 and then ask to try again … — red → green → commit
- [ ] 3.11 flow-testing: Then the check fails, saying order 1001 is at "crm" 2 times; Then the check passes — red → green → commit
- [ ] 3.12 flow-testing: Given the developer's source "shop" gives the orders 1001, 1002 and 1003 one at a time (and skips one order when it resumes); When the connector kit resumes it from each position it gave; Then the check fails, saying order 1002 is lost when the read resumes after order 1001 — red → green → commit

## 4. What no scenario drives — each arrives with the inner test that needs it

- [ ] 4.1 Engine reading: the position and the open read's cursor, resume after a crash, an incomplete read decides no deletes, dataset transforms (`Skip`, several records, a changed key, an error), the shape check (set aside, fail the version), the last copy counts, an empty complete read, `Full()` slices
- [ ] 4.2 Engine sealing: added, changed, unchanged, moved between slices, a source's delete, a full comparison's deletes and the cap, a version per slice with its blocks and counts, the position moved at sealing
- [ ] 4.3 Engine delivering: keys and `dest_ids`, `maybe_sent` and `find()`, `Retry` with and without `after` (capped), the last try, `Fail`, a programming error with its traceback, a crash and three crashes, a missing outcome, `refused`, deletes "skip", `replace_slice` complete blocks, order behind a failed version
- [ ] 4.4 The kit: memory source (cursor, full, deletes, block size), memory and recording destinations, faults, the controlled clock, the plugin's fixtures; connectors replaced by name, an unknown name refused
- [ ] 4.5 Connector kit: each check's pass and failure messages
- [ ] 4.6 Docs: the SDK's README (testing a flow), `docs/architecture.md` (the in-memory engine), ADR 0026; `fcon-sdk[testing]` in `pyproject.toml`
