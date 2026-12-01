"""The engine (ADR 0028): runs and their tasks, claimed with leases, in `fcon.run`, `fcon.task` and `fcon.task_attempt`.

Every operation takes the caller's open store `Transaction` (engine-core design decision 1), so a
task's effect and its "done" mark commit together. Nothing outside this package writes those
tables. The scheduler (#44) and the workers (#45) call it.
"""

ENGINE = "system:engine"  # who the engine's own moves are by (design decision 3)
