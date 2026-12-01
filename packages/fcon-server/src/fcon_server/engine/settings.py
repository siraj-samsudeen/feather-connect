"""The engine's numbers, handed in by its caller on every call (engine-core proposal, "Settings passed in").

The operator settings (#34) will supply them; until then the caller takes `default_settings()`,
#42's defaults.
"""

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class Settings:
    """How long a claim's lease lasts and how often it is renewed, how many tasks of one flow may be claimed at once.

    `tries` is how many attempts a task gets for passing errors before it fails.
    """

    lease: timedelta
    renew_every: timedelta
    cap_per_flow: int
    tries: int


def default_settings() -> Settings:
    """#42's defaults: 6 tries, a 30 s lease renewed every 10 s; 10 tasks of a flow at once, until #34 sets it."""
    return Settings(lease=timedelta(seconds=30), renew_every=timedelta(seconds=10), cap_per_flow=10, tries=6)
