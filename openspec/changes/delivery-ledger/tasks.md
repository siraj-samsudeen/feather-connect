## 1. First-time setup — `acceptance-tests/` exists; only what this change adds

- [x] 1.1 A scenario project (a page object writing it): a package declaring the orders dataset (by shop and day) and its routes, and the order-lines dataset with its parent route, whose destination is a test "warehouse" writing postings to a folder the scenario owns; the warehouse can be down, refuse a key, fail a slice, already hold a record, give ids, reverse, and kill its own process after writing; recorded in the run's database with `fcon catalog record`
- [x] 1.2 A page object for the developer's delivery commands (`fcon data deliver`, `deliveries`, `follow`, `retry`, `skip`, `supersede`, `replay`, `reverse`, `xref`, `set-aside`) and for `fcon holds`; output and exit codes kept, the texts steps rely on live in it

## 2. Step definitions — one task per group of pending steps; each = fails for the right reason → implement → passes → commit

- [x] 2.1 deliveries: a new version waits for each route; a switched-off route gets nothing
- [x] 2.2 deliveries: a paused route keeps its versions until the pause ends
- [x] 2.3 deliveries: delivering applies and counts applied, already current and refused; a refused record is set aside with its reason
- [x] 2.4 deliveries: following a record on a route shows it received, sent and answered
- [x] 2.5 deliveries: the warehouse down, then back: failed attempts recorded with their reason; sending a failed delivery again; catching up (HC-06)
- [x] 2.6 deliveries: a later version waits behind a failed one; other slices go on
- [x] 2.7 deliveries: killed before or after the hub recorded a block; a new package version installed mid-delivery; one posting each (HC-09, HC-15)
- [x] 2.8 deliveries: reversing an applied delivery with a reason
- [x] 2.9 deliveries: a moved record leaves its old slice on a route that replaces whole slices (HC-01)
- [x] 2.10 deliveries: skip with a reason; supersede by a complete version; supersede refused for changes only; replay; replay refused naming the newer version
- [x] 2.11 deliveries: a route added to a live flow, or switched on again, starts from the current state (HC-11)
- [x] 2.12 deliveries: a set-aside record sent again, dismissed, or replaced by a newer version (HC-10)
- [x] 2.13 deliveries: approval holds; approve and reject
- [x] 2.14 deliveries: cross-references kept and corrected
- [x] 2.15 deliveries: a child waits for its parent; set aside as "parent missing" after the route's limit
- [x] 2.16 server-commands: an approver's token lists, approves and rejects holds; a token without the right, or whose user is not an approver, is refused

## 3. What no scenario drives — each arrives with the inner test that needs it

- [x] 3.1 The migration `20261206T0900Z_delivery_ledger.sql` (design § Tables), the task's delivery foreign key, the token's `is_hold_approver`; the store's table descriptions; the answers' days made by the upgrade beside the record blocks', and readiness's check of them
- [x] 3.2 The state machine: every move of round 3's table allowed, every other refused; moves at the row version read
- [ ] 3.3 Concurrency: two starts of one route and slice; a route start racing a seal (neither misses a commit); a block marked done twice writes once
- [x] 3.4 Crash safety: a `running` attempt found by the next start is ended `crashed` and its first block not done is maybe sent
- [ ] 3.5 Holds for records (approval per record): taken out, the rest delivered; approved → a released delivery; rejected → set aside "rejected"; a released record replaced when a newer version reached the route
- [ ] 3.6 Lost versions mark their deliveries lost; a lost or expired version is refused for replay
- [ ] 3.7 Tenants: another tenant's deliveries, holds, cross-references and set-aside records are never read or written
- [ ] 3.8 Secrets: an error message holding a project secret is stored masked
- [ ] 3.9 `Destination.reverse` (optional) in the SDK, `implements` knows it; the catalog records whether a destination can reverse
- [ ] 3.10 The approver grant on tokens: `fcon tokens add --approver`, listed, effective only with the user's grant; `Action.DECIDE_HOLDS`
- [ ] 3.11 The commands' parsing, output and the error helper's messages
- [ ] 3.12 Docs: `docs/architecture.md` (the ledger), `docs/runbook.md` (a route stuck behind a failed delivery), `docs/requirements.md` § 7 (convention 18), `AGENTS.md` if a convention gains an exception

## 4. Completion

- [ ] 4.1 Run the full suite: every scenario passes, zero pending/undefined steps, HTML report generated
- [ ] 4.2 Every end-of-change check of the Python column passes (ruff, format, pyright strict, vulture, deptry per package, pytest with 100% coverage)
- [ ] 4.3 Run `openspec validate delivery-ledger --type change` before archive
