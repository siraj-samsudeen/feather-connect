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
- **The workers:** `fcon workers` (`--json` for a program) lists each worker not stopped: the
  package versions it hosts with their state (running; starting; failing), when it was last heard
  from, and "gone" once silent for 30 s; then each package version that waiting reads need and
  no live worker hosts. A worker's log lines are under `fcon.worker`, each naming the tenant,
  worker, task, run and package version; follow one task by its `task=` id.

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

### A worker is shown as gone

- **What it means:** the worker has not been heard from for 30 s: its process died or was killed,
  its machine stopped, or it can't reach the database. The tasks it was running stay claimed until
  their leases end, then the sweeper returns them to the queue: nothing is lost, they run again
  on another worker.
- **First checks:** whether the process or container is running; its last log lines ("a heartbeat
  failed" means it can't reach the database); the database's own health.
- **What to do:** start it again (`fcon worker --package ...`), or reach the database. A gone
  worker's row leaves the list once a week has passed and a worker starts.

### Waiting work for a version no worker hosts

- **What it means:** `fcon workers` says "no worker hosts <package> <version>, which waiting work
  needs": reads of that version are queued, and no live worker runs its code, so they wait.
  Nothing fails; they run once a worker hosts it.
- **First checks:** which version the running workers host (`fcon workers`); whether that
  version is recorded (`fcon catalog list`).
- **What to do:** start a worker with that version's package folder; a worker refuses a folder
  whose code differs from the recorded version, so record it first if the code changed.

### A host is failing

- **What it means:** a worker shows a package version as failing: its host could not load the
  package's code (a missing library, an error at import), and exited before answering. Its read
  was put back, spending no try, and the worker leaves that version's work alone for a pause
  that doubles at each failure in a row (5 s, then 10 s, up to 5 minutes), then tries again.
  Other versions on that worker, the one before it included, go on.
- **First checks:** the worker's log: "host failed to start" names the version, and the host's
  own lines just before it (`host <package> <version>: ...`) give the error and its traceback.
- **What to do:** a missing library: install it where the worker runs (hosts share the worker's
  libraries until D-06); the next try after the pause picks it up. An error in the code: the fix is
  a new version, so record it and start a worker for it. The failing state clears by itself once
  a host of that version answers.

## Alerts

None yet. Each alert a change adds gets an entry here: what it means, who is affected, first
checks, what to do, and when to escalate.
