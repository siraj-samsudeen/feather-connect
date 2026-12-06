"""The delivery ledger (delivery-ledger): deliveries per route, slice and commit, their order, attempts and holds.

Each service takes the caller's transaction, so a delivery's move and its task's move commit
together. Design § Decisions, ADRs 0033 and 0034.
"""
