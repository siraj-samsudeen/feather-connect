## 1. First-time setup — `acceptance-tests/` exists (issue 4); only what this change adds

- [x] 1.1 A page object for the developer's flow code: writes a package of the scenario's own (a flows module built from the scenario's words) into a folder of its own, runs a short Python script against it with the workspace's flow library, and keeps what it printed, its exit code and the catalog file it wrote; the texts the steps rely on live in it

## 2. Step definitions — one task per pending step; each = fails for the right reason → implement → passes → commit

### The catalog from the code

- [x] 2.1 flow-library: Given the developer has written the flow "orders-sync": the dataset "orders" keyed by …, split by the day of …, its changes found by …, sent to the destinations … — red → green → commit
- [x] 2.2 flow-library: When the developer writes the catalog of "shop-flows 1.0" from that code and records it — red → green → commit
- [x] 2.3 flow-library: Then the catalog lists the flow …, the dataset … and the routes … and …, each from … — red → green → commit

### Settings and secrets

- [x] 2.4 flow-library: Given … whose destination "crm" has a batch size, a whole number of 500 by default, and the secret "crm_token", which has no value anywhere (and its forms with a region, and with the secret alone) — red → green → commit
- [x] 2.5 flow-library: When the developer writes the catalog of "shop-flows 1.0" from that code — red → green → commit
- [x] 2.6 flow-library: Then the catalog describes the batch size of the route … as a whole number, 500 by default; And it names the secret …, without a value — red → green → commit
- [x] 2.7 flow-library: And the project sets the batch size of "crm" to 200 — red → green → commit
- [x] 2.8 flow-library: When the settings of "crm" are read with its batch size set to … for the environment — red → green → commit
- [x] 2.9 flow-library: Then the batch size in force is 100, set by the environment; And the region in force is "in", set by the code — red → green → commit
- [x] 2.10 flow-library: Then they are refused, saying the batch size set for the environment is not a whole number; And they say to give a whole number, such as 500 — red → green → commit
- [x] 2.11 flow-library: When the settings of "crm" are read with the value of "crm_token" set for the environment; Then the settings show the secret … masked, without its value — red → green → commit

### Mistakes in the code

- [x] 2.12 flow-library: Given … its dataset "orders" declared without a key — red → green → commit
- [x] 2.13 flow-library: Then it is refused, saying the dataset "orders" has no key; And it says to name the field that identifies a record — red → green → commit

### The shape check

- [x] 2.14 flow-library: Given … its dataset "orders" declaring the shape: … (and "that an invalid record fails the read") — red → green → commit
- [x] 2.15 flow-library: When orders 1001 and 1002 are checked against that shape, order 1002 without its total — red → green → commit
- [x] 2.16 flow-library: Then order 1001 goes on; And order 1002 is set aside, because its total is missing — red → green → commit
- [x] 2.17 flow-library: Then the whole read fails, because the total of order 1002 is missing — red → green → commit

### The contract

- [x] 2.18 flow-library: Given the developer has written the flow "orders-sync" for contract N of the flow library — red → green → commit
- [x] 2.19 flow-library: When the flow library checks the contract of "shop-flows 1.0"; Then it is refused …, And it says to install …; Then it is accepted — red → green → commit

## 3. What no scenario drives — each arrives with the inner test that needs it

- [ ] 3.1 Move issue 35's fingerprint and slice rules into `fcon_sdk.core` (`refactor:`, same pass count); `fcon-server` depends on `fcon-sdk`; the server keeps `ensure_partition` and the `--by`/`--slice` parsing
- [x] 3.2 Declarations: every refusal of `Dataset`, `Flow`, `Route`, `Cursor`, `Full`, `Events`, the partition schemes and `ParentRoute`, each naming what is wrong and the fix (names, key, change, `on_invalid`, write mode and dedupe key, a pushed dataset split other than by key hash, two routes with one name, a destination not repeat-safe or `search_first` without `find`)
- [x] 3.3 Connectors: `Source` and `Destination` defaults (`write` through `write_each`, the optional methods), and which optional ones a connector implements
- [x] 3.4 Contract types: `Block` (cursor size cap, `last`), `Deleted`, `Skip`, `Position`, `Partition`, `SourceChange`, `Change`, `ChangeBlock`, `Outcome`, `Outcomes.all_applied`, `Retry`, `Fail`
- [x] 3.5 Settings: each field type from text and from typed values, `| None`, a field with no default and no value, a name no field has, a secret's value in the project refused, a secret with no value; the JSON schema of every type
- [x] 3.6 Reading declarations: a module's flows, datasets and routes, a package's submodules, a dataset declared outside any flow, a name declared twice, an import that fails naming the missing module
- [x] 3.7 Core: the shape check's reasons; fingerprints with `fingerprint_exclude`; routing a record to its partition with its UTC range; record key, `change_id`, block key and idempotency key; the last copy of a key counts; a version waits behind any earlier one not done on its route
- [x] 3.8 Core: a key's split pieces compared with the stored ones (a disappeared piece's delete, a deleted key's one delete per piece); the `maybe_sent` rule; `find()` called in block order for maybe-sent changes of a `search_first` destination only, its results kept as outcomes and the rest left to write; a change missing from `Outcomes` is a `Retry` for the block
- [x] 3.9 Docs: the SDK's README, `docs/architecture.md` (the shared core), ADR 0025
