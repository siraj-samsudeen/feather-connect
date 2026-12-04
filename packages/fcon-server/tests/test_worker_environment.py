"""The environment a package host starts with (engine-workers, design decision 2; ADR 0031).

Built from an allow-list: what the operating system needs to start Python, and the package
folder on the import path; never an `FCON_*` setting, a database address or a secret.
"""

from pathlib import Path

from fcon_server.worker.environment import host_environment

PACKAGE = Path("/packages/orders-1.0")
SECRETS = {"FCON_DATABASE_URL": "postgresql://fcon@db/fcon", "FCON_SECRET_KEY": "s3cret", "CLOUD_TOKEN": "t0ken"}


def test_on_windows_a_host_gets_only_what_python_needs_to_start():
    worker = {"PATH": r"C:\Python", "SYSTEMROOT": r"C:\Windows", "TEMP": r"C:\Temp", "TMP": r"C:\Temp", **SECRETS}

    environment = host_environment(worker, PACKAGE, is_windows=True)

    assert environment.keys() == {"PATH", "SYSTEMROOT", "TEMP", "TMP", "PYTHONPATH"}


def test_elsewhere_a_host_gets_only_what_python_needs_to_start():
    worker = {"PATH": "/usr/bin", "HOME": "/home/fcon", "LANG": "C.UTF-8", "SYSTEMROOT": "unused", **SECRETS}

    environment = host_environment(worker, PACKAGE, is_windows=False)

    assert environment.keys() == {"PATH", "HOME", "LANG", "PYTHONPATH"}


def test_an_allowed_variable_the_worker_lacks_is_left_out():
    environment = host_environment({"PATH": "/usr/bin"}, PACKAGE, is_windows=False)

    assert environment.keys() == {"PATH", "PYTHONPATH"}
