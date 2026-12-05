# Deliveries

## Purpose
A dataset's new versions go to each of its routes, such as a shop's orders going to a warehouse.
A delivery is one version on its way to one route. The hub keeps a ledger of every delivery: its
state, each attempt, the exact records sent and what the destination answered for each, so an
operator can see what happened and nothing fails silently. Each version takes effect on a route
once, in order within its slice, even when a process dies part-way; a problem with one slice or
one record stops only that slice or that record. Until the deliver task runs on workers, a
developer delivers a route's waiting versions from the command line. Covers R3.1, R3.7, R3.10,
R3.11, R3.25, R3.26, R5.5, R6.3, R6.4, R6.6, R6.7, R6.9, R6.10, R6.11, R7.5, R7.19, R7.23,
R8.2, R8.3 and R8.12, with the hard cases HC-01, HC-06, HC-09, HC-10, HC-11 and HC-15.

## ADDED Requirements

### Requirement: Each new version waits for each route
The system SHALL give each new version of a slice a delivery to every route of its dataset, a paused route included, and none to a route that is switched off.

#### Scenario: A new version waits for the warehouse

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
When the user reads orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
Then the route "warehouse" has 1 delivery, of version 1 of "Shop 12 · 18 Oct 2026", waiting
```

#### Scenario: A switched-off route gets nothing

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the route "warehouse" is switched off
When the user reads orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
Then the route "warehouse" has no deliveries
```

### Requirement: A delivery counts what the destination did with each record
The system SHALL count a delivery's records by what the destination answered: applied, already current there, or refused; a refused record is set aside with the destination's reason while the rest are applied.

#### Scenario: The warehouse takes two orders and refuses one

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the warehouse refuses order 1003, saying "unknown product"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
When the user delivers to the warehouse
Then the delivery of version 1 is applied, with 2 applied and 1 refused
And order 1003 is set aside on the route "warehouse", saying "unknown product"
```

### Requirement: See what was sent and what was answered
The system SHALL show, for any record of a delivery, what the hub received, what it sent and what the destination answered.

#### Scenario: Following an order on the warehouse route

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
When the user follows order 1002 on the route "warehouse"
Then it shows the order as received, as sent, and the warehouse's answer "applied"
```

### Requirement: A destination that is down never stops reading
The system SHALL store what is read while a destination is down, record each failed attempt with its reason, and deliver every waiting version, in order, once the destination is back.

#### Scenario: The warehouse catches up after it was down

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the warehouse is down
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
And the user has read the same three orders again, with order 1002's amount changed
When the warehouse is back, and the user retries the failed delivery and delivers to the warehouse
Then the deliveries of versions 1 and 2 are applied, in that order
And the delivery of version 1 shows a failed attempt, saying the warehouse could not be reached
```

### Requirement: A slice's versions go in order
The system SHALL start a slice's delivery on a route only once every earlier delivery of that slice on that route is applied, skipped, superseded, reversed or lost, and show which one it waits behind; other slices and routes go on.

#### Scenario: A later version waits behind a failed one

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the warehouse fails every delivery of "Shop 12 · 18 Oct 2026"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has read order 1004 of shop 12, ordered on 19 Oct 2026
And the user has read the same three orders of 18 Oct again, with order 1002's amount changed
When the user delivers to the warehouse
Then the delivery of version 1 of "Shop 12 · 18 Oct 2026" is failed
And the delivery of version 2 of "Shop 12 · 18 Oct 2026" is waiting behind version 1
And the delivery of version 1 of "Shop 12 · 19 Oct 2026" is applied
```

### Requirement: A version takes effect once, even after a crash
The system SHALL mark each block of a delivery done only after the destination answered for it, send it with the same key on every retry, and resume a stopped delivery at its first block not done, so nothing is sent twice.

#### Scenario: A delivery killed part-way posts each order once

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse" in blocks of 2
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And delivering was killed after the warehouse took the first block, before the hub recorded it
When the user delivers to the warehouse
Then the delivery of version 1 is applied
And the warehouse holds one posting each of orders 1001, 1002 and 1003
```

#### Scenario: New code deployed mid-delivery

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse" in blocks of 2
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And delivering was killed after the hub recorded the first block
And a new version of the package has been installed
When the user delivers to the warehouse
Then the delivery of version 1 is applied
And the warehouse holds one posting each of orders 1001, 1002 and 1003
```

### Requirement: An operator reverses a delivery
The system SHALL let an operator reverse an applied delivery, with a reason, on a route whose destination can undo what it did.

#### Scenario: Postings reversed on request

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
When the user reverses the delivery of version 1, saying "posted to the wrong period", and delivers to the warehouse
Then the delivery of version 1 is reversed
And the warehouse holds no posting of orders 1001, 1002 and 1003
```

### Requirement: A record that moves leaves no stale copy
The system SHALL send a record that moved to another slice as an update in its new slice, and, on a route that replaces whole slices, also send its old slice without it.

#### Scenario: A moved order leaves its old day at the warehouse

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse", which replaces whole slices
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
And the user has read order 1002 again, now ordered on 19 Oct 2026
When the user delivers to the warehouse
Then the warehouse's slice "Shop 12 · 18 Oct 2026" holds orders 1001 and 1003
And the warehouse's slice "Shop 12 · 19 Oct 2026" holds order 1002
```

### Requirement: Skip, supersede and replay
The system SHALL let an operator skip a delivery with a reason, supersede a failed one by a newer version that holds the whole slice, and replay a kept version as a new delivery, refusing a replay while a newer version of that slice is waiting, applying or applied on that route.

#### Scenario: A failed delivery superseded by a complete read

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the warehouse is down
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
And the user has read that slice in full, and it returns orders 1001 and 1002 only
When the warehouse is back, and the user supersedes the failed delivery of version 1 by version 2, and delivers to the warehouse
Then the delivery of version 1 is superseded by version 2
And the delivery of version 2 is applied
And the warehouse holds orders 1001 and 1002 only
```

#### Scenario: Replaying an older version is refused

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has read the same three orders again, with order 1002's amount changed
And the user has delivered to the warehouse
When the user replays version 1 to the warehouse, saying "the warehouse lost a day"
Then the replay is refused, naming version 2 as applied on the route
```

### Requirement: A route added to a live flow starts from the current state
The system SHALL start a route added to a dataset that already has versions, or switched on again, from the current state of each slice, then send it every later version; a route switched on again says when it restarted.

#### Scenario: The ledger first receives the current orders, then follows live

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has read the same three orders again, with order 1002's amount changed
When the route "ledger" is added to the dataset
And the user reads order 1004 of shop 12, ordered on 18 Oct 2026
Then the route "ledger" has a starting delivery of "Shop 12 · 18 Oct 2026" with 3 orders, followed by version 3
```

#### Scenario: A route switched on again says it restarted

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the route "warehouse" is switched off
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
When the route "warehouse" is switched on again
Then the route "warehouse" has a starting delivery of "Shop 12 · 18 Oct 2026" with 3 orders
And the route "warehouse" says it restarted from the current state today
```

### Requirement: A record set aside is resolved
The system SHALL let an operator send a record set aside again once its cause is fixed, or dismiss it with a reason, and resolve it as replaced when a newer version of that record reaches the same route.

#### Scenario: A refused order is replaced by its next version

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the warehouse refuses order 1003, saying "unknown product"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
And the warehouse now takes order 1003
When the user reads order 1003 again, with its amount changed, and delivers to the warehouse
Then order 1003's set-aside record on the route "warehouse" is replaced
```

#### Scenario: A set-aside order sent again

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the warehouse refuses order 1003, saying "unknown product"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
And the warehouse now takes order 1003
When the user sends order 1003's set-aside record again, and delivers to the warehouse
Then order 1003's set-aside record on the route "warehouse" is resolved
```

### Requirement: Approval holds a delivery for a person
The system SHALL hold each delivery of a route that needs approval until an approver approves it, which lets it go, or rejects it with a reason, which skips it; a held delivery holds back only its own slice on its route.

#### Scenario: An approved delivery goes

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse", which needs approval
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
When an approver approves the hold on version 1, saying "checked the totals", and the user delivers to the warehouse
Then the delivery of version 1 is applied
```

#### Scenario: A rejected delivery is skipped

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse", which needs approval
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
When an approver rejects the hold on version 1, saying "wrong prices"
Then the delivery of version 1 is skipped, saying "wrong prices"
```

### Requirement: Each record's id at the destination is kept
The system SHALL keep, per route, the id the destination gave each record, so a later change updates that record there, and let an operator look it up and correct it.

#### Scenario: An update goes to the id the warehouse gave

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
When the user reads order 1002 again, with its amount changed, and delivers to the warehouse
Then the warehouse's id for order 1002 is the one it gave first
And the warehouse holds one posting of order 1002, with the new amount
```

#### Scenario: An operator corrects an id

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And the user has delivered to the warehouse
When the user corrects the warehouse's id for order 1002 to "W-77", saying "merged at the warehouse"
Then the warehouse's id for order 1002 is "W-77"
```

### Requirement: A child record waits for its parent
The system SHALL hold back a record of a route that names a parent route until its parent record has reached that route, then send it; a child still waiting after the route's limit is set aside as "parent missing", naming its parent.

#### Scenario: An order line waits for its order

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And a dataset of order lines, delivered to the route "warehouse-lines", whose parent is the order on "warehouse"
And the user has read order line 1 of order 1001
And the user has delivered the order lines to the warehouse
And order line 1 waits for order 1001
When the user reads order 1001 of shop 12, ordered on 18 Oct 2026, and delivers to the warehouse
Then order line 1 has reached the warehouse
```

#### Scenario: A line whose order never comes is set aside

```gherkin
Given a dataset of orders, split by shop and by day, delivered to the route "warehouse"
And a dataset of order lines, delivered to the route "warehouse-lines", whose parent is the order on "warehouse", waiting at most 1 second
And the user has read order line 1 of order 1001
And the user has delivered the order lines to the warehouse
When 2 seconds pass, and the user delivers the order lines to the warehouse
Then order line 1 is set aside on the route "warehouse-lines" as "parent missing", naming order 1001
```
