"""A running task's lease renewal, on a thread of its own (engine-workers, design decision 3).

The task's lease is renewed every `renew_every` in a short transaction of its own (#42 round 3).
"""

import threading
from collections.abc import Callable

from fcon_server.engine.claims import ClaimedTask
from fcon_server.engine.leases import renew
from fcon_server.engine.settings import Settings
from fcon_server.store.context import Context
from fcon_server.store.transaction import Store


class Renewal:
    """Renews one claimed task's lease until `finish`."""

    def __init__(
        self, store: Store, context: Context, claimed: ClaimedTask, settings: Settings, give_up: Callable[[], None]
    ) -> None:
        self._store = store
        self._context = context
        self._claimed = claimed
        self._settings = settings
        self._give_up = give_up
        self._finished = threading.Event()
        self._thread = threading.Thread(target=self._renew, name=f"fcon-renew-{claimed.id}", daemon=True)

    def start(self) -> None:
        """Starts renewing."""
        self._thread.start()

    def finish(self) -> None:
        """Stops renewing, once the task has ended."""
        self._finished.set()
        self._thread.join()

    def _renew(self) -> None:
        """Renews the lease every `renew_every` until finished."""
        while not self._finished.wait(self._settings.renew_every.total_seconds()):
            with self._store.transaction(self._context) as tx:
                renew(tx, self._claimed, self._settings)
