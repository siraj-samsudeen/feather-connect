# running-work Specification

## Purpose
The operator runs the product's work on workers: processes that take the next piece of work a
flow needs, such as reading a dataset, run it and record how it ended. Capacity grows by starting
more workers, on one machine or several. A flow's code comes in a package, and each recorded
release of it is a package version, kept in the catalog: the product's list of what each package
declares. A worker runs each package version's code in a separate process of its own, its host,
so a package never reaches the product's database, its secrets or another package, and a package
that hangs or crashes is stopped without touching any other. Each kind of work has a time limit,
set by the operator. Until packages are installed by the product, a worker is started with the
folders of the packages it should run.

## Requirements

### Requirement: Workers are seen at work
The system SHALL show the operator each running worker: the code version it runs, the package versions it hosts, and when it was last heard from. A worker silent for half a minute is shown as gone.

#### Scenario: A started worker is listed

```gherkin
Given the package "orders" version "1.0" is in the catalog
When the operator starts a worker for the package "orders"
Then the list of workers shows one worker hosting "orders" version "1.0"
And it was last heard from within the last half minute
```

#### Scenario: A killed worker is shown as gone

```gherkin
Given a worker for the package "orders" is running
When the worker's process is killed without warning
Then half a minute later the list of workers shows that worker as gone
```

### Requirement: Only matching code is hosted
The system SHALL refuse to start a worker for a package folder whose code differs from the version recorded in the catalog, saying which package differs and what to do.

#### Scenario: Changed code is refused

```gherkin
Given the package "orders" version "1.0" is in the catalog
And the developer has changed the package's code without recording it
When the operator starts a worker for the package "orders"
Then the worker does not start
And it says the code of "orders" differs from version "1.0" in the catalog, and to record it first
```

### Requirement: Work waits for a worker that hosts its version
The system SHALL give each piece of work only to a worker hosting its package version, and SHALL show a version that waiting work needs and no worker hosts.

#### Scenario: Work for an unhosted version is pointed out

```gherkin
Given a read of the dataset "orders" is waiting to run on "orders" version "1.0"
And the only worker running hosts "orders" version "2.0"
When the operator looks at the list of workers
Then it says no worker hosts "orders" version "1.0"
And the read is still waiting
```

### Requirement: A dataset read runs on a worker
The system SHALL run a waiting read of a dataset on a worker hosting its package version, storing the records read, ready to be sealed, and the read's counts.

#### Scenario: A read is stored

```gherkin
Given the source of the dataset "orders" holds 3 orders
And a read of the dataset "orders" is waiting to run on "orders" version "1.0"
When the operator starts a worker for the package "orders"
Then the read ends done, having read 3 records
And the 3 records are stored, ready to be sealed
```

### Requirement: Each piece of work runs on its own version
The system SHALL run two versions of one package side by side, each piece of work on the version it was started with.

#### Scenario: Two versions read side by side

```gherkin
Given a worker hosts "orders" version "1.0" and "orders" version "2.0"
And a read of the dataset "orders" is waiting on version "1.0"
And a read of the dataset "returns" is waiting on version "2.0"
When the worker runs them
Then each read ends done, read by the code of its own version
```

### Requirement: A package's code is kept apart
The system SHALL run a package's code with no way to the product's database address or its secret key.

#### Scenario: The package finds no database address

```gherkin
Given the read of the dataset "orders" looks for the product's database address and secret key
When a worker runs the read
Then the read ends done, recording that it found neither
```

### Requirement: A hung package is stopped alone
The system SHALL stop a package whose work passes its time limit, try that work again later, and keep running other packages on the same worker.

#### Scenario: A hung read is stopped and the other package goes on

```gherkin
Given a worker hosts the packages "orders" and "invoices"
And the read of the dataset "orders" hangs
When the read passes its time limit
Then the read of "orders" is stopped, to be tried again later
And a read of the dataset "invoices" on the same worker ends done
```

### Requirement: Work that keeps crashing its package fails
The system SHALL fail a piece of work after its package crashed on it three times, saying so, and go on with other work.

#### Scenario: A read that crashes its package three times fails

```gherkin
Given the read of the dataset "orders" crashes its package every time
When the worker has tried it three times
Then the read is failed, saying its package crashed three times
And the worker goes on taking other work
```

### Requirement: A worker stops cleanly
The system SHALL let a worker asked to stop finish the work it is doing and take no more; a worker that stopped this way leaves the list of workers instead of showing as gone.

#### Scenario: Stopping mid-read

```gherkin
Given a worker is part way through a slow read of the dataset "orders"
And another read is waiting
When the operator asks the worker to stop
Then the read it was doing ends done
And the waiting read is still waiting
And the worker is no longer listed
```
