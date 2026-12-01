"""The engine's numbers, handed in by its caller on every call (engine-core proposal, "Settings passed in").

The operator settings (#34) will supply them; until then the caller does.
"""

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class Settings:
    """How long a claim's lease lasts, and how many tasks of one flow may be claimed at once."""

    lease: timedelta
    cap_per_flow: int
