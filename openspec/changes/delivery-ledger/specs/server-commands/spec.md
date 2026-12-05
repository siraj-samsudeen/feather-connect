# Server Commands

## ADDED Requirements

### Requirement: An approver decides holds from the command line
The system SHALL let a token carrying the right to decide holds, given to a user who may decide them, list an environment's holds and approve or reject one with a reason; any other token is refused.

#### Scenario: An approver's token approves a held delivery

```gherkin
Given a dataset of orders on "staging", delivered to the route "warehouse", which needs approval
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And an administrator has made the token "lead" for the approver "dana" with the operator role and the right to decide holds on "staging"
When the user lists the holds of "staging" with that token, and approves the hold on version 1, saying "checked the totals"
Then the hold on version 1 is approved by "dana", saying "checked the totals"
```

#### Scenario: An approver's token rejects a held delivery

```gherkin
Given a dataset of orders on "staging", delivered to the route "warehouse", which needs approval
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And an administrator has made the token "lead" for the approver "dana" with the operator role and the right to decide holds on "staging"
When the user rejects the hold on version 1 with that token, saying "wrong prices"
Then the hold on version 1 is rejected by "dana", saying "wrong prices"
```

#### Scenario: A token without the right cannot decide

```gherkin
Given a dataset of orders on "staging", delivered to the route "warehouse", which needs approval
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And an administrator has made the token "ci" for the approver "dana" with the operator role on "staging"
When the user approves the hold on version 1 with that token, saying "checked the totals"
Then the command fails, saying deciding holds needs the right to decide holds
And the hold on version 1 is still waiting
```

#### Scenario: A token whose user is not an approver cannot decide

```gherkin
Given a dataset of orders on "staging", delivered to the route "warehouse", which needs approval
And the user has read orders 1001, 1002 and 1003 of shop 12, ordered on 18 Oct 2026
And an administrator has made the token "ops" for the operator "lee", who is not an approver, with the right to decide holds on "staging"
When the user approves the hold on version 1 with that token, saying "checked the totals"
Then the command fails, saying deciding holds needs the right to decide holds
```
