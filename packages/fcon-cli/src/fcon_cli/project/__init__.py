"""The project commands: `fcon new`, `check`, `run`, `test` and `build`, offline (#49 point 7; issue 52).

Each works on a developer's project (`layout`), reports what it found as findings in one report
(`findings`), printed through the error helper or as JSON, and ends with exit code 0, 1 or 2.
They use the flow library (declarations, settings, the in-memory engine) and never reach the
server or its database (convention 16).
"""
