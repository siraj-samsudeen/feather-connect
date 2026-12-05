"""A running task's lease renewal, on a thread of its own (engine-workers, design decision 3).

The task's lease is renewed every `renew_every` in a short transaction of its own (#42 round 3),
keeping the time of the last good renewal by `time.monotonic()`, which no change of the system's
clock moves. A renewal that fails is tried again at the next tick. Once the last good one is older
than the lease less one renewal (20 s of a 30 s lease), or at once when the claim is someone
else's, the task is given up: `given_up` is set and `give_up` called (the supervisor kills the
host), and nothing more is written for it; the sweeper returns the task to the queue. A renewal
that gives back the task's cancel flag sets `cancel_asked`: the read ends after its current block.
"""

import logging
import threading
import time
from collections.abc import Callable

from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.errors import LeaseLostError
from fcon_server.engine.leases import renew
from fcon_server.engine.settings import Settings
from fcon_server.store.context import Context
from fcon_server.store.errors import StoreError
from fcon_server.store.transaction import Store

log = logging.getLogger("fcon.worker")


class Renewal:
    """Renews one claimed task's lease until `finish`, or gives the task up; `given_up` says whether it did."""

    def __init__(
        self, store: Store, context: Context, claimed: ClaimedTask, settings: Settings, give_up: Callable[[], None]
    ) -> None:
        self._store = store
        self._context = context
        self._claimed = claimed
        self._settings = settings
        self._give_up = give_up
        self._finished = threading.Event()
        self.given_up = threading.Event()
        self.cancel_asked = threading.Event()
        self._thread = threading.Thread(target=self._renew, name=f"fcon-renew-{claimed.id}", daemon=True)

    def start(self) -> None:
        """Starts renewing."""
        self._thread.start()

    def finish(self) -> None:
        """Stops renewing, once the task has ended."""
        self._finished.set()
        self._thread.join()

    def _renew(self) -> None:
        """The renewal thread's work: keeps the lease until finished, else gives the task up."""
        if self._kept_until_finished():
            return
        log.warning("task %s: given up, its lease is lost; the sweeper returns it", self._claimed.id)
        self.given_up.set()
        self._give_up()

    def _kept_until_finished(self) -> bool:
        """Renews the lease every `renew_every`: true once finished, false as soon as the lease is lost."""
        margin_s = (self._settings.lease - self._settings.renew_every).total_seconds()
        last_good = time.monotonic()
        while not self._finished.wait(self._settings.renew_every.total_seconds()):
            try:
                with self._store.transaction(self._context) as tx:
                    if renew(tx, self._claimed, self._settings):
                        self.cancel_asked.set()
                last_good = time.monotonic()
            except LeaseLostError:
                return False
            except StoreError as err:
                log.warning("task %s: a lease renewal failed, tried again at the next: %s", self._claimed.id, err)
            if time.monotonic() - last_good >= margin_s:
                return False
        return True
