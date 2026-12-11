"""No estimate may use anything from after the date it claims to be made.

Each test changes every price the estimate shouldn't know about. Nothing should move.
"""

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from houseprices.evaluate import Split, dataset
from houseprices.features import (
    NEARBY,
    REGISTRATION_LAG,
    add_history,
    add_nearby,
    add_neighbours,
    add_trends,
    nearby_pool,
    price_levels,
)
from houseprices.model import NEIGHBOURS, PLACE, PREVIOUS, TREND, own_averages
from houseprices.months import month_index

HISTORY = ["level_now", *PREVIOUS, *TREND, *NEARBY]


def add_all(targets: pl.DataFrame, sales: pl.DataFrame, trained_to: int) -> pl.DataFrame:
    homes = add_trends(add_history(targets, sales, trained_to), sales)
    return add_nearby(homes, nearby_pool(sales, since=trained_to - 40), price_levels(sales))


def spoil_after(sales: pl.DataFrame, month: int) -> pl.DataFrame:
    """Multiply the price of every later sale by a different large amount."""
    later = pl.col("month") > month
    size = 1 + pl.col("id").cast(pl.Int64) % 7
    return sales.with_columns(pl.when(later).then(pl.col("y") + size).otherwise("y").alias("y"))


# The middle month of a quarter matters: its quarter is only part-finished.
@pytest.mark.parametrize("sold_in", ["2025-01", "2025-02", "2025-03", "2025-07", "2026-08"])
def test_training_sales_cannot_see_the_future(sales: pl.DataFrame, sold_in: str) -> None:
    month = month_index(sold_in)
    known_to = month - REGISTRATION_LAG
    targets = sales.filter(pl.col("month") == month)
    before = add_all(targets, sales, trained_to=month)
    after = add_all(targets, spoil_after(sales, known_to), trained_to=month)
    assert before["earlier_sales"].sum() > 0
    assert before["near_30"].is_not_null().any() and before["near_drift"].is_not_null().any()
    assert_frame_equal(before.select(HISTORY), after.select(HISTORY))


def test_test_sales_cannot_see_past_the_training_date(sales: pl.DataFrame) -> None:
    split = Split("2025-01", "2026-05", "2026-07", "2026-08")
    trained_to = month_index("2026-04")
    before = dataset(sales, split)["test"]
    after = dataset(spoil_after(sales, trained_to), split)["test"]
    features = [*PREVIOUS, *NEIGHBOURS, *PLACE, *TREND, *NEARBY]
    assert_frame_equal(before.select(features), after.select(features))


def test_neighbours_stop_before_training_starts(sales: pl.DataFrame) -> None:
    up_to = month_index("2024-09")
    targets = sales.filter(pl.col("month") >= month_index("2025-01"))
    before = add_neighbours(targets, sales, up_to)
    after = add_neighbours(targets, spoil_after(sales, up_to), up_to)
    new = ["postcode_relative", "sector_relative"]
    assert_frame_equal(before.select(new), after.select(new))


def test_training_averages_exclude_the_sale_itself(sales: pl.DataFrame) -> None:
    learn = sales.filter(pl.col("month") >= month_index("2025-01"))
    before = own_averages(learn).sort("id")
    one = before["id"][10]
    changed = learn.with_columns(
        pl.when(pl.col("id") == one).then(pl.col("y") + 50).otherwise("y").alias("y")
    )
    after = own_averages(changed).sort("id")
    assert_frame_equal(
        before.filter(pl.col("id") == one).select(PLACE),
        after.filter(pl.col("id") == one).select(PLACE),
    )
    # ... but its neighbours do notice, so the check above isn't passing by accident.
    assert not before["kind_y"].equals(after["kind_y"])


def test_the_check_itself_works(sales: pl.DataFrame) -> None:
    """Spoiling prices the estimate IS allowed to see must change it."""
    month = month_index("2025-07")
    targets = sales.filter(pl.col("month") == month)
    before = add_all(targets, sales, trained_to=month)
    after = add_all(targets, spoil_after(sales, month - 24), trained_to=month)
    for name in ("updated_last", "updated_district", "near_30", "near_drift"):
        assert not before[name].equals(after[name]), name
