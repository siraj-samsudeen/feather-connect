"""`fcon workers [--json]`: the list of workers (running-work; engine-workers, design decisions 5 and 6).

It prints what the server's list of workers gives (`fcon_server.worker.listing`), the one the
workers page will show: the workers not stopped, those gone, and the package versions queued reads
need that no live worker hosts. It acts as `system:cli` in the request's tenant.
"""

import json
from typing import TextIO

from fcon_cli.services import cli_caller, open_store
from fcon_cli.settings import DatabaseSettings
from fcon_server.worker.heartbeats import Hosted
from fcon_server.worker.listing import WorkerListing, list_workers


def _hosted_json(hosted: tuple[Hosted, ...]) -> list[dict[str, str]]:
    """Package versions as the JSON answer gives them: {"package", "version"} each."""
    return [{"package": each.package, "version": each.version} for each in hosted]


def listing_json(listing: WorkerListing) -> dict[str, object]:
    """The list as `fcon workers --json` answers it: {"workers": [...], "unhosted": [...]}."""
    workers = [
        {
            "id": str(worker.id),
            "code_version": worker.code_version,
            "hosts": _hosted_json(worker.hosts),
            "last_heard_from": worker.last_heard_at.isoformat(),
            "gone": worker.is_gone,
        }
        for worker in listing.workers
    ]
    return {"workers": workers, "unhosted": _hosted_json(listing.unhosted)}


def show_list(settings: DatabaseSettings, out: TextIO) -> None:
    """Print on `out` the list of workers, as JSON."""
    listing = list_workers(open_store(settings), cli_caller())
    print(json.dumps(listing_json(listing)), file=out)
