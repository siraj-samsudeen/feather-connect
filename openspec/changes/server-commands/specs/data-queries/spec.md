# Data Queries

A developer with a developer's token looks at what a dataset has stored on an environment with
one SQL query from the command line, read-only, and no database password. A query sees ordinary
tables, each named after its dataset: the dataset's current records, what each of its versions
contained, and the list of its versions with their counts. Personal fields, which a dataset
declares, show masked unless the token has the right to see personal data. A query sees only
its own tenant's data (a tenant is one customer's own space on a server), and is limited in time
and rows. Every query is recorded in the audit log. Queries are for looking; for reporting, a
team has the data delivered to a database it queries with its own tools. Covers R1.11.

## ADDED Requirements

### Requirement: Query a dataset's current records
The system SHALL let a developer query a dataset's current records, one row per record, with its fields.

#### Scenario: The current orders are counted

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3
And the user has a developer's token for "staging"
When the user queries "staging" counting the orders
Then the answer is one row: 3
```

### Requirement: Query what each version contained
The system SHALL let a developer query what each version of a dataset added, changed or deleted.

#### Scenario: Order 2 shows as changed in the second version

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3
And a second read changed the total of order 2
And the user has a developer's token for "staging"
When the user queries "staging" for the changes of the dataset's second version
Then the answer is one row: order 2, changed
```

### Requirement: Query the versions
The system SHALL let a developer query the list of a dataset's versions with their counts.

#### Scenario: Each version shows its counts

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3
And a second read changed the total of order 2
And the user has a developer's token for "staging"
When the user queries "staging" for the versions of "shop-flows.orders"
Then the answer shows version 1 with 3 added and version 2 with 1 changed
```

### Requirement: Personal fields are masked without the grant
The system SHALL mask a dataset's personal fields in every answer unless the token has the right to see personal data.

#### Scenario: The email shows masked

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3, with "email" a personal field
And the user has a developer's token for "staging" without the right to see personal data
When the user queries "staging" for the email of order 1
Then the answer shows the email masked
```

#### Scenario: The email shows with the grant

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3, with "email" a personal field
And the user has a developer's token for "staging" with the right to see personal data
When the user queries "staging" for the email of order 1
Then the answer shows the email of order 1
```

### Requirement: A query only reads
The system SHALL run only a single query that reads, and refuse anything else, saying so.

#### Scenario: The orders are still there after a delete is refused

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3
And the user has a developer's token for "staging"
When the user queries "staging" deleting the orders
Then the command fails, saying a query must be one select
And the dataset still holds the orders 1, 2 and 3
```

### Requirement: A query uses only allowed functions and tables
The system SHALL refuse a query that calls a function or reads a table outside the allowed ones, naming it.

#### Scenario: The function that changes the database's settings is named

```gherkin
Given the user has a developer's token for "staging"
When the user queries "staging" calling the function that changes the database's settings
Then the command fails, naming the function as not allowed in a query
```

#### Scenario: The database's own list of users is named

```gherkin
Given the user has a developer's token for "staging"
When the user queries "staging" reading the database's own list of users
Then the command fails, naming the table as not allowed in a query
```

### Requirement: A query sees only its tenant's data
The system SHALL show a query only its own tenant's data, whatever the query says.

#### Scenario: Another tenant's orders are not counted

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3
And another tenant on "staging" has the dataset "shop-flows.orders" with 5 orders
And the user has a developer's token for "staging"
When the user queries "staging" counting the orders
Then the answer is one row: 3
```

### Requirement: A long answer is cut at the row cap
The system SHALL return at most the environment's row cap, saying when the answer was cut.

#### Scenario: The answer says it was cut at 5

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3
And the row cap of "staging" is 5 rows
And the user has a developer's token for "staging"
When the user queries "staging" for every pair of orders
Then the answer shows 5 rows, saying it was cut at 5 of more
```

### Requirement: A slow query is stopped
The system SHALL stop a query that runs longer than the environment's time limit, saying so.

#### Scenario: The answer says the query ran too long

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds 30 orders
And the time limit of "staging" is 1 second
And the user has a developer's token for "staging"
When the user queries "staging" for every combination of seven orders
Then the command fails, saying the query ran longer than 1 second
```

### Requirement: Every query is recorded
The system SHALL record every query in the audit log, with its text and the token that ran it.

#### Scenario: The audit log keeps the query and its token

```gherkin
Given the dataset "shop-flows.orders" on "staging" holds the orders 1, 2 and 3
And an administrator has made the token "ci" with the developer role on "staging"
When the user queries "staging" counting the orders with that token
Then the audit log records the query counting the orders, run by the token "ci"
```
