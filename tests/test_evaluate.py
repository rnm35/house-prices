import numpy as np
import polars as pl
import pytest

from houseprices.evaluate import DEVELOPMENT, FINAL_TEST_STARTS, Split, evaluate
from houseprices.model import HOME, NEIGHBOURS, PLACE, stretch


def test_a_previous_price_helps(sales: pl.DataFrame) -> None:
    """A small version of the real result, on made-up sales where quality is hidden."""
    without = evaluate(sales, features=HOME + PLACE + NEIGHBOURS)["sold before"]
    with_it = evaluate(sales)["sold before"]
    assert with_it["typical_miss"] < 0.6 * without["typical_miss"]
    assert 0.6 < with_it["range_right"] <= 1


def test_the_result_is_repeatable(sales: pl.DataFrame) -> None:
    assert evaluate(sales) == evaluate(sales)


def test_stretching_gives_the_right_coverage() -> None:
    actual = np.random.default_rng(0).normal(0, 1, 50_000)
    low, high = np.full(50_000, -0.5), np.full(50_000, 0.5)  # far too narrow
    s = stretch(low, high, actual)
    assert np.mean(np.abs(actual) <= 0.5 + s) == pytest.approx(0.8, abs=0.01)


def test_the_final_months_are_locked() -> None:
    with pytest.raises(ValueError, match="final test"):
        Split("2025-01", "2026-05", "2026-07", FINAL_TEST_STARTS).check()
    Split("2025-01", "2026-05", "2026-07", FINAL_TEST_STARTS).check(final=True)
    DEVELOPMENT.check()


def test_periods_must_be_in_order() -> None:
    with pytest.raises(ValueError, match="order"):
        Split("2026-05", "2025-01", "2026-07", "2026-08").check()
