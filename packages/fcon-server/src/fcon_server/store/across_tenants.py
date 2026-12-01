"""The only statements that run across tenants (engine-core design decision 2, ADR 0027), by name.

The engine's claim and the sweeper's scans serve every tenant, so they can't be scoped to one.
`Transaction.fetch_across_tenants` runs a statement named here and refuses anything else; each
row it gives carries its tenant, and every later statement runs in a context built from it.
"""

from collections.abc import Mapping
from typing import LiteralString

STATEMENTS: Mapping[str, LiteralString] = {}
