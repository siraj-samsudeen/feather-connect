# Deployment

## ADDED Requirements

### Requirement: Runs its workers from the same image
The standard setup on one machine SHALL run a worker beside the product, from the same image and with the same settings, so the work flows need runs as soon as the product starts.

#### Scenario: The standard setup starts a worker

```gherkin
Given a new, empty Postgres 18 database
When the operator starts the standard setup on one machine
Then the list of workers shows one worker, last heard from moments ago
```
