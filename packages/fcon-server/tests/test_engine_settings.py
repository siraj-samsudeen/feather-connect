"""The engine's numbers (engine-core task 4.6): one frozen value, with #42's defaults from one function.

The operator settings (#34) will supply them; until then every caller hands in this value.
"""

from datetime import timedelta

from fcon_server.engine.settings import default_settings


def test_the_defaults_are_six_tries_and_a_30_s_lease_renewed_every_10_s():
    settings = default_settings()

    assert (settings.tries, settings.lease, settings.renew_every) == (6, timedelta(seconds=30), timedelta(seconds=10))
