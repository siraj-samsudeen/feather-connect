"""Prints a package's definitions as JSON: run as `python -m fcon_server.worker.describe <module> <package> <version>`.

The worker runs it in a process of its own, with a host's environment and the package's `src`
on the import path (`fcon_server.worker.code`), so the package's code is imported where no
database address or secret is. The definitions are those `fcon build` writes for the catalog.
"""

import json
import sys
from collections.abc import Sequence

from fcon_sdk import import_declarations
from fcon_sdk.catalog import catalog_definitions


def main(argv: Sequence[str]) -> None:
    """Prints the definitions of the package whose code is the module `argv[0]`, named `argv[1]` at version `argv[2]`."""
    module, package, version = argv
    definitions = catalog_definitions(import_declarations(module), package=package, version=version)
    print(json.dumps(definitions))


if __name__ == "__main__":  # pragma: no cover - run with a host's environment, which coverage's settings never reach
    main(sys.argv[1:])
