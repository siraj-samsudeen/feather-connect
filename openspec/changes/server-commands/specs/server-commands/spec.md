# Server Commands

A developer, an operator, CI or an AI agent reaches a server from the command line on any
machine, without signing in to the dashboard and without the database's address. An
environment is one server with its own database, such as staging or production; the command
line knows each by a name the user gives it. A token is a long secret an administrator makes for
one environment: it carries a role (viewer, operator, developer or administrator, with the same
rights as a user of that role) and, when needed, the right to see personal data. Every server
command takes the environment's name, sends the token, and answers as text or in the same form
a program reads from the project commands. In a protected environment, such as production,
every change needs a reason, the same rule as for operator settings. Covers R1.5 (in part),
R1.10 and R10.4.

## ADDED Requirements

### Requirement: An administrator gives out tokens
The system SHALL let an administrator make a token for an environment, with a role and, when asked, the right to see personal data.

#### Scenario: The new token shows the environment's name

```gherkin
Given an administrator has made the token "ci" with the developer role on "staging"
When the user asks for the status of "staging" with that token
Then the answer names the environment "staging"
```

### Requirement: An administrator revokes a token
The system SHALL let an administrator revoke a token, which stops working at once, and record that in the audit log.

#### Scenario: A revoked token is refused

```gherkin
Given an administrator has made the token "ci" with the developer role on "staging"
And the administrator has revoked the token "ci"
When the user asks for the status of "staging" with that token
Then the command fails, saying the token is not valid for "staging"
And it says to ask an administrator for a new token
And the audit log records the revocation of "ci"
```

### Requirement: An expired token is refused
The system SHALL refuse a token after its expiry, the same way as an unknown or revoked one.

#### Scenario: The token's last day has passed

```gherkin
Given an administrator made the token "ci" with the developer role on "staging" to last 1 day, 2 days ago
When the user asks for the status of "staging" with that token
Then the command fails, saying the token is not valid for "staging"
```

### Requirement: A token is never sent unprotected
The system SHALL refuse to send a token over plain http to any machine but the user's own.

#### Scenario: A plain http address is refused before anything is sent

```gherkin
Given the environment "staging" is set to a plain http address on another machine
When the user asks for the status of "staging"
Then the command fails, saying the address must start with https
And the server receives nothing
```

### Requirement: See an environment's status
The system SHALL show an environment's name, whether it is protected, how many workers are running, and each flow with its last run.

#### Scenario: The status shows a flow's failed run

```gherkin
Given the flow "shop-flows.orders-sync" on "staging" whose last run failed
When the user asks for the status of "staging"
Then the answer shows "shop-flows.orders-sync" with its last run failed
```

### Requirement: See the latest runs
The system SHALL list an environment's latest runs, newest first, of every flow or of one, each with its failed tasks.

#### Scenario: The failed run comes first, with its failed task

```gherkin
Given the flow "shop-flows.orders-sync" on "staging" whose last run failed in its read task
When the user lists the runs of "shop-flows.orders-sync" on "staging"
Then the answer shows the failed run first, with its failed read task
```

### Requirement: Retry a failed task
The system SHALL let an operator retry a failed task, which is queued to run again.

#### Scenario: The task shows as queued again

```gherkin
Given the flow "shop-flows.orders-sync" on "staging" whose last run failed in its read task
And the user has an operator's token for "staging"
When the user retries the failed read task
Then the answer says the task is queued to run again
```

### Requirement: A command beyond the token's role is refused and recorded
The system SHALL refuse a command the token's role does not allow, name the role it needs, and record the refusal in the audit log.

#### Scenario: A viewer's token cannot retry

```gherkin
Given the flow "shop-flows.orders-sync" on "staging" whose last run failed in its read task
And the user has a viewer's token for "staging"
When the user retries the failed read task
Then the command fails, saying retrying needs an operator
And the audit log records the refusal
```

#### Scenario: An operator's token cannot query

```gherkin
Given the user has an operator's token for "staging"
When the user queries "staging" counting the orders
Then the command fails, saying querying needs a developer
And the audit log records the refusal
```

### Requirement: A change in a protected environment needs a reason
The system SHALL refuse a change made by a server command in a protected environment without a reason, and keep the reason on the change's audit record.

#### Scenario: "production" asks for a reason

```gherkin
Given the flow "shop-flows.orders-sync" on the protected environment "production" whose last run failed in its read task
And the user has an operator's token for "production"
When the user retries the failed read task without a reason
Then the command fails, saying "production" needs a reason for every change
```

#### Scenario: The audit log keeps the reason

```gherkin
Given the flow "shop-flows.orders-sync" on the protected environment "production" whose last run failed in its read task
And the user has an operator's token for "production"
When the user retries the failed read task, giving the reason "the shop's server is back"
Then the audit log records the retry with the reason "the shop's server is back"
```

### Requirement: A name another package declares is found
The system SHALL, when checking a project against an environment, report each flow, dataset or route name that another package there already declares.

#### Scenario: The check names the other package

```gherkin
Given the package "returns-flows" on "staging" declares the dataset "shop-flows.orders"
And the developer has started the flow "orders-sync" in an empty folder named "shop-flows"
When the developer checks the project against "staging"
Then the check fails, saying "shop-flows.orders" is already declared by "returns-flows" on "staging"
```

### Requirement: A setting with no value anywhere is found
The system SHALL, when checking a project against an environment, report each setting with no value in the code, the project or the environment.

#### Scenario: A value set on the environment passes

```gherkin
Given the developer has started the flow "orders-sync" in an empty folder named "shop-flows"
And its connector needs the setting "region", with no value in the code or the project
And an operator has set "region" to "eu" on "staging"
When the developer checks the project against "staging"
Then the check passes with no finding
```

#### Scenario: A value set nowhere fails

```gherkin
Given the developer has started the flow "orders-sync" in an empty folder named "shop-flows"
And its connector needs the setting "region", with no value in the code or the project
When the developer checks the project against "staging"
Then the check fails, saying "region" has no value on "staging"
```

### Requirement: A program reads every server command's answer
The system SHALL give every server command's answer in the project commands' readable form and exit codes.

#### Scenario: A program reads the environment's name

```gherkin
Given an administrator has made the token "ci" with the developer role on "staging"
When a program asks for the status of "staging" with that token
Then the answer names the environment "staging"
And the exit code says the command was fine
```
