"""A dataset's slices in the store, and the `fcon data` texts that name them (stored-versions, design decision 10)."""

from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from fcon_sdk.core.partitions import Field, Scheme
from fcon_server.data.partitions import ensure_partition, parse_scheme, parse_slice
from fcon_server.store.context import Context
from fcon_server.store.ids import new_id
from fcon_server.store.transaction import Store

BY_SHOP_AND_DAY = Scheme((Field("shop", "value", "shop"), Field("day", "day", "ordered_at")))


# -- the command line's texts ---------------------------------------------------------------------


def test_a_by_text_gives_the_scheme_in_order():
    assert parse_scheme("shop,day:ordered_at") == BY_SHOP_AND_DAY


def test_a_by_text_gives_months_and_buckets():
    assert parse_scheme("month:ordered_at,bucket:32", time_zone="Europe/Berlin") == Scheme(
        (Field("month", "month", "ordered_at"), Field("bucket", "bucket", buckets=32)), time_zone="Europe/Berlin"
    )


def test_an_empty_by_text_is_no_scheme():
    assert parse_scheme("") == Scheme()


@pytest.mark.parametrize(
    ("text", "names"),
    [("week:ordered_at", "week"), ("bucket:none", "bucket"), ("bucket:0", "bucket"), ("day:", "day")],
    ids=["unknown-kind", "bucket-not-a-number", "no-buckets", "no-time-field"],
)
def test_a_by_text_it_cannot_read_is_refused(text: str, names: str):
    with pytest.raises(ValueError, match=names):
        parse_scheme(text)


def test_an_unknown_time_zone_is_refused():
    with pytest.raises(ValueError, match="Mars/Olympus"):
        parse_scheme("day:ordered_at", time_zone="Mars/Olympus")


def test_a_slice_text_gives_typed_values():
    assert parse_slice(BY_SHOP_AND_DAY, "shop=12,day=2026-10-18") == {"shop": 12, "day": "2026-10-18"}


def test_a_slice_text_keeps_a_value_that_is_not_a_number_as_text():
    assert parse_slice(Scheme((Field("shop", "value", "shop"),)), "shop=north") == {"shop": "north"}


def test_a_slice_text_gives_a_month_and_a_bucket():
    scheme = parse_scheme("month:ordered_at,bucket:32")

    assert parse_slice(scheme, "month=2026-10,bucket=7") == {"month": "2026-10", "bucket": 7}


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("shop=12", "day"),
        ("shop=12,day=2026-10-18,colour=red", "colour"),
        ("shop=12,day=18 Oct", "day"),
        ("shop,day=2026-10-18", "shop"),
    ],
    ids=["a-field-missing", "an-unknown-field", "a-day-not-a-date", "no-equals-sign"],
)
def test_a_slice_text_it_cannot_read_is_refused(text: str, names: str):
    with pytest.raises(ValueError, match=names):
        parse_slice(BY_SHOP_AND_DAY, text)


@pytest.mark.parametrize(
    ("text", "names"),
    [("month=October,bucket=7", "month"), ("month=2026-10,bucket=32", "bucket"), ("month=2026-10,bucket=x", "bucket")],
    ids=["a-month-not-a-month", "a-bucket-out-of-range", "a-bucket-not-a-number"],
)
def test_a_month_or_bucket_it_cannot_read_is_refused(text: str, names: str):
    with pytest.raises(ValueError, match=names):
        parse_slice(parse_scheme("month:ordered_at,bucket:32"), text)


# -- the partition's row --------------------------------------------------------------------------


@pytest.mark.database
def test_a_slice_is_made_once_per_dataset_and_values(store: Store, tenant: Context):
    dataset_id = new_id()
    with store.transaction(tenant) as tx:
        first = ensure_partition(tx, dataset_id, BY_SHOP_AND_DAY, {"shop": 12, "day": "2026-10-18"})
        again = ensure_partition(tx, dataset_id, BY_SHOP_AND_DAY, {"day": "2026-10-18", "shop": 12})

    assert again.id == first.id


@pytest.mark.database
def test_a_slice_keeps_its_values_and_utc_bounds(store: Store, tenant: Context):
    in_berlin = Scheme(BY_SHOP_AND_DAY.fields, time_zone="Europe/Berlin")
    with store.transaction(tenant) as tx:
        partition = ensure_partition(tx, new_id(), in_berlin, {"shop": 12, "day": "2026-10-18"})

    assert (partition.values, partition.values_key, partition.starts_at, partition.ends_at) == (
        {"shop": 12, "day": "2026-10-18"},
        '{"day":"2026-10-18","shop":12}',
        datetime(2026, 10, 17, 22, tzinfo=ZoneInfo("UTC")),
        datetime(2026, 10, 18, 22, tzinfo=ZoneInfo("UTC")),
    )


@pytest.mark.database
def test_a_new_slice_has_no_versions_yet(store: Store, tenant: Context):
    with store.transaction(tenant) as tx:
        partition = ensure_partition(tx, new_id(), Scheme(), {})

    assert partition.last_version_number == 0


@pytest.mark.database
def test_the_same_values_in_another_dataset_are_another_slice(store: Store, tenant: Context):
    with store.transaction(tenant) as tx:
        first = ensure_partition(tx, new_id(), Scheme(), {})
        other = ensure_partition(tx, new_id(), Scheme(), {})

    assert other.id != first.id


@pytest.mark.database
def test_a_slice_keeps_the_labels_last_shown(store: Store, tenant: Context):
    dataset_id = new_id()
    with store.transaction(tenant) as tx:
        ensure_partition(tx, dataset_id, BY_SHOP_AND_DAY, {"shop": 12, "day": "2026-10-18"}, {"shop": "Old Street"})
        partition = ensure_partition(
            tx, dataset_id, BY_SHOP_AND_DAY, {"shop": 12, "day": "2026-10-18"}, {"shop": "Harbour Street"}
        )

    assert partition.labels == {"shop": "Harbour Street"}


@pytest.mark.database
def test_a_slice_shown_without_labels_keeps_its_own(store: Store, tenant: Context):
    dataset_id = new_id()
    with store.transaction(tenant) as tx:
        ensure_partition(tx, dataset_id, BY_SHOP_AND_DAY, {"shop": 12, "day": "2026-10-18"}, {"shop": "Old Street"})
        partition = ensure_partition(tx, dataset_id, BY_SHOP_AND_DAY, {"shop": 12, "day": "2026-10-18"})

    assert partition.labels == {"shop": "Old Street"}


@pytest.mark.database
def test_another_tenants_slice_is_never_reused(store: Store, new_tenant: Callable[[], Context]):
    dataset_id = new_id()
    first_tenant, second_tenant = new_tenant(), new_tenant()
    with store.transaction(first_tenant) as tx:
        first = ensure_partition(tx, dataset_id, Scheme(), {})
    with store.transaction(second_tenant) as tx:
        second = ensure_partition(tx, dataset_id, Scheme(), {})

    assert second.id != first.id
