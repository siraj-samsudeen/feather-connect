"""The run's clock: the time a run reads, and how it waits between attempts (#49 point 6, "controlled time").

The in-memory engine never sleeps: it waits by moving its clock on, so a test of retries takes no
real time and sees exactly how long the engine waited (design decision 4). A test makes its own
`ControlledClock` to set the time; an engine made without one starts its clock at the real time.
"""

from datetime import UTC, datetime, timedelta


class ControlledClock:
    """A clock that shows a time of the test's choosing, and moves only when told to or when the engine waits."""

    def __init__(self, now: datetime | None = None) -> None:
        self._now = now if now is not None else datetime.now(UTC)
        self.waited = timedelta(0)

    def now(self) -> datetime:
        """The clock's time, in UTC."""
        return self._now

    def advance(self, length: timedelta) -> None:
        """Moves the clock on by `length`, as a test does to let time pass."""
        self._now += length

    def wait(self, length: timedelta) -> None:
        """Waits `length` without any real wait: moves the clock on and adds it to `waited`."""
        self.advance(length)
        self.waited += length
