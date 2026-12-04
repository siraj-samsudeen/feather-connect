"""The worker (ADR 0031): a supervisor that claims tasks and the package hosts that run package code.

The supervisor holds the database address; a host runs one package version in its own process,
sees no database and no secret, and talks to the supervisor only through `protocol`.
"""
