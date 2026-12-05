"""`fcon workers [--json]`: the list of workers (running-work; engine-workers, design decisions 5 and 6).

It prints what the server's list of workers gives (`fcon_server.worker.listing`), the one the
workers page will show: the workers not stopped, those gone, and the package versions queued reads
need that no live worker hosts. It acts as `system:cli` in the request's tenant.
"""

import json
from typing import TextIO

from fcon_cli.services import cli_caller, open_store
from fcon_cli.settings import DatabaseSettings
from fcon_cli.table import print_table
from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.listing import ListedWorker, WorkerListing, list_workers


def _hosted_json(hosted: tuple[Hosted, ...]) -> list[dict[str, str]]:
    """Package versions as the JSON answer gives them: {"package", "version"} each."""
    return [{"package": each.package, "version": each.version} for each in hosted]


def _hosts_json(worker: ListedWorker) -> list[dict[str, str]]:
    """A worker's hosts as the JSON answer gives them: {"package", "version", "state"} each."""
    return [{"package": each.package, "version": each.version, "state": worker.states[each]} for each in worker.hosts]


def _hosts_text(worker: ListedWorker) -> str:
    """A worker's hosts for the table: "package version" each, with its state when it is not running."""
    return ", ".join(
        f"{each.package} {each.version}" + ("" if worker.states[each] == "running" else f" ({worker.states[each]})")
        for each in worker.hosts
    )


def listing_json(listing: WorkerListing) -> dict[str, object]:
    """The list as `fcon workers --json` answers it: {"workers": [...], "unhosted": [...]}."""
    workers = [
        {
            "id": str(worker.id),
            "code_version": worker.code_version,
            "hosts": _hosts_json(worker),
            "last_heard_from": worker.last_heard_at.isoformat(),
            "gone": worker.is_gone,
        }
        for worker in listing.workers
    ]
    return {"workers": workers, "unhosted": _hosted_json(listing.unhosted)}


HEADINGS = ("WORKER", "CODE", "HOSTS", "LAST HEARD FROM", "STATE")


def _print_workers(listing: WorkerListing, out: TextIO) -> None:
    """Print on `out` the workers as a table: each one's id, code version, hosts, last heartbeat and state."""
    if not listing.workers:
        print("no worker is running.", file=out)
        return
    rows = [
        (
            str(worker.id),
            worker.code_version,
            _hosts_text(worker),
            worker.last_heard_at.isoformat(timespec="seconds"),
            "gone" if worker.is_gone else "running",
        )
        for worker in listing.workers
    ]
    print_table([HEADINGS, *rows], out)


def _print_text(listing: WorkerListing, out: TextIO) -> None:
    """Print on `out` the workers, then a line for each package version waiting work needs and no worker hosts."""
    _print_workers(listing, out)
    for each in listing.unhosted:
        print(f"no worker hosts {each.package} {each.version}, which waiting work needs.", file=out)


def show_list(settings: DatabaseSettings, out: TextIO, *, as_json: bool) -> None:
    """Print on `out` the list of workers, as JSON or as a table."""
    listing = list_workers(open_store(settings), cli_caller())
    if as_json:
        print(json.dumps(listing_json(listing)), file=out)
    else:
        _print_text(listing, out)
