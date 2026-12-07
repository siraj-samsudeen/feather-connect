# Running Work

## ADDED Requirements

### Requirement: A run goes from reading to delivering on workers
The system SHALL take a waiting run of a flow all the way on workers: plan what it reads, read it, seal what was read into a version, and send that version to each of the flow's routes. The run succeeds once its reading and sealing are done; its deliveries go on by themselves.

#### Scenario: A run's orders reach the warehouse

```gherkin
Given the source of the dataset "orders" holds 3 orders
And the flow "orders" sends the dataset "orders" to the route "warehouse"
And a run of the flow "orders" is waiting
When the operator starts a worker for the package "orders"
Then the run succeeds
And the dataset "orders" has version 1, with 3 records added
And the route "warehouse" received the 3 orders
```

### Requirement: A delivery's code is kept apart
The system SHALL run a destination's code with no way to the product's database address or its secret key, as it runs a source's.

#### Scenario: The destination finds no database address

```gherkin
Given the source of the dataset "orders" holds 3 orders
And the route "warehouse" looks for the product's database address and secret key
And a run of the flow "orders" is waiting
When the operator starts a worker for the package "orders"
Then the route "warehouse" received the 3 orders, recording that it found neither
```

### Requirement: A failing delivery fails alone
The system SHALL fail a delivery whose destination refuses it for good, saying why, without failing the run that read and sealed the version, or the flow's other routes.

#### Scenario: The warehouse refuses the version and the run still succeeds

```gherkin
Given the source of the dataset "orders" holds 3 orders
And the flow "orders" sends the dataset "orders" to the routes "warehouse" and "archive"
And the route "warehouse" refuses every block, saying "the warehouse is closed for stock-taking"
And a run of the flow "orders" is waiting
When the operator starts a worker for the package "orders"
Then the run succeeds
And the delivery of version 1 to "warehouse" fails, saying "the warehouse is closed for stock-taking"
And the route "archive" received the 3 orders
```

### Requirement: A run whose reading fails, fails
The system SHALL fail a run when its planning, a read or its seal fails, saying why, and send nothing from it.

#### Scenario: An empty read fails the run

```gherkin
Given the source of the dataset "orders" holds no orders
And the dataset "orders" may not be empty
And a run of the flow "orders" is waiting
When the operator starts a worker for the package "orders"
Then the run fails, saying the read of "orders" returned nothing
And the route "warehouse" received nothing
```

### Requirement: Waiting work is counted by kind
The system SHALL show the operator how much work of each kind (planning, reading, sealing, delivering) waits for a worker.

#### Scenario: A waiting run shows as planning to do

```gherkin
Given a run of the flow "orders" is waiting
And no worker is running
When the operator looks at the list of workers
Then it says 1 piece of planning waits, and no reading, sealing or delivering
```
