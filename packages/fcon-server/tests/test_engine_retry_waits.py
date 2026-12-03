"""The wait before a retry (engine-core task 4.2, design "Retry waits"): no database.

It roughly doubles from the first wait, is shortened at random by up to half, never passes the
longest wait, and honours a "retry after" from the other system up to its cap. The random part
is handed in, so each case is exact.
"""

from dataclasses import replace
from datetime import timedelta

import pytest

from fcon_server.engine.attempts import retry_wait
from fcon_server.engine.settings import default_settings

SETTINGS = replace(
    default_settings(),
    first_wait=timedelta(minutes=1),
    longest_wait=timedelta(minutes=10),
    retry_after_cap=timedelta(minutes=20),
)


def test_the_first_retry_waits_the_first_wait():
    assert retry_wait(SETTINGS, 1, jitter=0) == timedelta(minutes=1)


@pytest.mark.parametrize(("try_number", "minutes"), [(2, 2), (3, 4), (4, 8)])
def test_each_retry_waits_twice_the_one_before(try_number: int, minutes: int):
    assert retry_wait(SETTINGS, try_number, jitter=0) == timedelta(minutes=minutes)


def test_a_wait_never_passes_the_longest_wait():
    assert retry_wait(SETTINGS, 30, jitter=0) == timedelta(minutes=10)


@pytest.mark.parametrize(("jitter", "seconds"), [(0.5, 45), (0.999, 30.03)])
def test_the_random_part_shortens_a_wait_by_up_to_half(jitter: float, seconds: float):
    assert retry_wait(SETTINGS, 1, jitter=jitter) == timedelta(seconds=seconds)


def test_a_retry_after_longer_than_the_wait_is_honoured():
    assert retry_wait(SETTINGS, 1, jitter=0, retry_after=timedelta(minutes=5)) == timedelta(minutes=5)


def test_a_retry_after_shorter_than_the_wait_leaves_the_wait():
    assert retry_wait(SETTINGS, 3, jitter=0, retry_after=timedelta(seconds=5)) == timedelta(minutes=4)


def test_a_retry_after_is_honoured_up_to_its_cap():
    assert retry_wait(SETTINGS, 1, jitter=0, retry_after=timedelta(hours=2)) == timedelta(minutes=20)


def test_the_default_waits_between_six_tries_add_up_to_about_30_minutes():
    waits = [retry_wait(default_settings(), try_number, jitter=0) for try_number in range(1, 6)]

    assert sum(waits, timedelta()) == timedelta(minutes=30)
