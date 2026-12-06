# Runbook

What an operator looks at, and what to do, when something is wrong. Written for someone who did
not build the feature. A change that adds an alert adds its entry here (`change-modes`
§ Definition of Done).

## How to look

- **Is it running?** `/healthz` answers while the server process runs.
- **Is it ready?** `/readyz` answers `{"status": "ready", ...}` (200) when the server can also
  use the database; otherwise `{"status": "not ready", ...}` (503), and the host stops sending it
  traffic. It never says why, since anyone can ask: the cause is in the server's log.
- **The database's upgrades:** `fcon db status` lists the upgrades applied, with when they ran,
  and those waiting; it changes nothing. `fcon db upgrade` applies the waiting ones.
- **Logs:** one JSON object per line, each with the `tenant` and a `request_id`; follow one
  request by its id. A password, a session id or a form token never appears in a log line.

## Common situations

### The server is up but not ready

- **What it means:** `/readyz` answers `not ready`: the database can't be reached, or it waits
  for an upgrade.
- **First checks:** the server's log, which names the cause; `fcon db status`; the database's
  own health.
- **What to do:** start or reach the database; or run `fcon db upgrade`. The server becomes ready
  by itself once the database is.

### The record blocks are running out of days

- **What it means:** the server's log warns that the record blocks have partitions for fewer
  than 30 days after today. The stored data keeps each read's records in a table split by UTC
  day, and each upgrade makes the days from today through 90 ahead. When today's is missing,
  the server is not ready: no read can be stored.
- **First checks:** `fcon db status`; when the last upgrade ran.
- **What to do:** run `fcon db upgrade`, even with no upgrade waiting: it makes the missing
  days. The warning goes once the days are there.

### A person says they can't sign in

- **What it means:** usually a mistyped password, or repeated failures being slowed: after 3
  failures in 15 minutes for one name or from one address, each attempt waits, up to a minute.
  No account is ever locked.
- **First checks:** the audit records for that name (refused sign-ins, waits); whether the user is
  disabled (`fcon users list`).
- **What to do:** ask them to wait a minute and try once more. Resetting someone's password
  comes with the user-management pages; until then, a lost password needs a new user.

### The first administrator's password was lost

- **What to do:** on the host, `fcon users add <name> --admin` makes another administrator; the
  command asks for the password.

### An operator's value is for a name the code no longer has

- **What it means:** a new package version no longer declares a flow, dataset or route that an
  operator had set a value for. The value is kept, never dropped, and does nothing until a later
  version declares that name again. Recording the version printed a warning, and the server's
  log has a `fcon.catalog` warning naming it.
- **First checks:** `fcon settings list` shows every operator value, flagged "no longer in the
  code"; ask the package's developer whether the name was renamed without `renamed_from`.
- **What to do:** if the name was renamed, set the value again on the new name; then, or if the
  name is gone for good, `fcon settings clear <name> <setting> --reason "..."`.

### Work waits, and no worker runs it

Run `fcon workers` (with `docker compose -f deploy/compose.yaml exec worker` before it on one
machine). A worker shown as gone has been silent for 30 s: look at its logs, and restart it. A
version listed as one no worker hosts needs a worker started with that package's folder; until
packages are installed by the product, the setup's worker hosts none. A read that ends with "its
package crashed" counts against its task; at the third it fails: read the worker's log lines
naming the task (`package host … said:`) for the package's own output.

### A route is stuck behind a failed delivery

A route works each slice in order, so one failed delivery stops that slice on that route, and
only there (other routes and slices go on).

- **First checks:** `fcon data deliveries <route>` lists the slice's deliveries; the failed one
  shows its attempts, each with the error kind and message, and the ones behind it say which
  version they wait behind. `fcon data set-aside <route>` lists records refused one by one.
- **What to do:** if the cause is fixed (a password, a missing field at the destination),
  `fcon data retry <delivery id>`. If a newer version holds the slice's whole state, `fcon data
  supersede <delivery id> --by <newer id>` lets the newer one carry it. If the version should
  never go, `fcon data skip <delivery id> --reason "..."`; the skip is recorded with the reason.
  A delivery held for approval waits for `fcon holds approve` or `reject`.
- **When to escalate:** a delivery that fails again after a retry, with an error that names the
  product rather than the destination, goes to the developers with its attempts' output.

## Alerts

None yet. Each alert a change adds gets an entry here: what it means, who is affected, first
checks, what to do, and when to escalate.
