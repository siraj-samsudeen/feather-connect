"""Reading a package's declarations by importing its modules (#49 round 1: "loading a package runs its code").

Importing a module runs its declarations, which connect nowhere and read no secret; this
collects the flows and datasets it binds at module level, and the datasets and routes the flows
hold, each once, in the order they are first met. A package's submodules are imported too. A
module that cannot be imported gives the error code `import-failed`, naming the missing module
(an optional extra such as `fcon-sdk[sql]` included); two declarations of one name in the
package are refused. The host runs this with a time limit (build 4); the project commands (#52)
and the catalog writer call it.
"""

import importlib
import pkgutil
from collections.abc import Iterable
from dataclasses import dataclass
from types import ModuleType

from fcon_sdk.declarations import Dataset, Flow, Route
from fcon_sdk.errors import FlowCodeError


@dataclass(frozen=True)
class Declarations:
    """What a package declares: its flows, datasets and routes, each once, in the order met."""

    flows: tuple[Flow, ...]
    datasets: tuple[Dataset, ...]
    routes: tuple[Route, ...]


def _imported(name: str) -> ModuleType:
    """The module `name`, imported.

    Raises `FlowCodeError` with the code `import-failed` when it, or what it imports, is missing.
    """
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as err:
        missing = err.name or name
        raise FlowCodeError(
            "import-failed",
            name,
            f"{name} cannot be imported: the module {missing} is missing",
            f"Install the package that gives {missing} (an optional extra such as fcon-sdk[sql], when it is one), "
            "or correct the import.",
        ) from None


def _modules(name: str) -> list[ModuleType]:
    """The module `name` and, when it is a package, every module under it."""
    module = _imported(name)
    found = [module]
    if hasattr(module, "__path__"):
        prefix = module.__name__ + "."
        found += [_imported(each.name) for each in pkgutil.walk_packages(module.__path__, prefix)]
    return found


def _once[T](items: Iterable[T]) -> list[T]:
    """Each item once, by identity, in the order first met."""
    seen: dict[int, T] = {}
    for item in items:
        seen.setdefault(id(item), item)
    return list(seen.values())


def _refuse_names_twice(kind: str, names: list[str]) -> None:
    """Refuses a name two declarations of one kind share."""
    if twice := next((name for name in names if names.count(name) > 1), None):
        raise FlowCodeError(
            f"{kind}-named-twice",
            f"{kind} {twice}",
            f"two {kind}s of the package are named {twice}",
            f"Give each {kind} its own name{', such as Route(destination, name=...)' if kind == 'route' else ''}.",
        )


def read_declarations(*modules: ModuleType) -> Declarations:
    """The declarations bound at module level in `modules`, and what their flows hold.

    Raises `FlowCodeError` when two flows, datasets or routes of the package share a name.
    """
    bound = [value for module in modules for value in vars(module).values()]
    flows = _once(value for value in bound if isinstance(value, Flow))
    datasets = _once([*(value for value in bound if isinstance(value, Dataset)), *(flow.dataset for flow in flows)])
    routes = _once(route for flow in flows for route in flow.routes)
    _refuse_names_twice("flow", [flow.name for flow in flows])
    _refuse_names_twice("dataset", [dataset.name for dataset in datasets])
    _refuse_names_twice("route", [route.local_name for route in routes])
    return Declarations(tuple(flows), tuple(datasets), tuple(routes))


def import_declarations(*names: str) -> Declarations:
    """Imports the named modules or packages, with their submodules, and reads what they declare.

    Raises `FlowCodeError` for a module that cannot be imported, a mistake in a declaration, or
    a name declared twice.
    """
    return read_declarations(*(module for name in names for module in _modules(name)))
