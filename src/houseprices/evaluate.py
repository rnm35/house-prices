"""Train on the past, then score on later sales."""

from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from .features import REGISTRATION_LAG, add_history, add_neighbours
from .model import PriceModel, own_averages, place_averages
from .months import month_index

FINAL_TEST_STARTS = "2026-10"  # see docs/evaluation.md


@dataclass(frozen=True)
class Split:
    """Four back-to-back periods, as YYYY-MM. Each starts where the one before ends."""

    learn_from: str
    adjust_from: str
    test_from: str
    test_to: str  # included

    def check(self, final: bool = False) -> None:
        months = [month_index(m) for m in vars(self).values()]
        if not months[0] < months[1] < months[2] <= months[3]:
            raise ValueError("periods must be in order")
        if months[3] >= month_index(FINAL_TEST_STARTS) and not final:
            raise ValueError(f"{FINAL_TEST_STARTS} onwards is kept for the final test")


DEVELOPMENT = Split("2025-01", "2026-05", "2026-07", "2026-08")


def dataset(sales: pl.DataFrame, split: Split) -> dict[str, pl.DataFrame]:
    """Existing homes sold in each period, with everything known about them beforehand."""
    a, b, c, d = (month_index(m) for m in vars(split).values())
    homes = sales.filter((pl.col("new") == "N") & pl.col("month").is_between(a, d))
    homes = add_history(homes, sales, trained_to=b - 1)
    # The last whole quarter known to the very first training sale.
    neighbours_to = (a - REGISTRATION_LAG + 1) // 3 * 3 - 1
    homes = add_neighbours(homes, sales, neighbours_to)
    learn, adjust, test = (
        homes.filter(pl.col("month").is_between(x, y - 1)) for x, y in ((a, b), (b, c), (c, d + 1))
    )
    return {
        "learn": own_averages(learn),
        "adjust": place_averages(learn, adjust),
        "test": place_averages(learn, test),
    }


def score(test: pl.DataFrame, low: Any, mid: Any, high: Any) -> dict[str, float]:
    y = test["y"].to_numpy()
    miss = np.abs(np.exp(mid - y) - 1)
    return {
        "sales": float(len(y)),
        "typical_miss": float(np.median(miss)),
        "within_10": float((miss <= 0.1).mean()),
        "within_20": float((miss <= 0.2).mean()),
        "range_right": float(((y >= low) & (y <= high)).mean()),
        "range_width": float(np.median(np.exp(high - mid) - np.exp(low - mid))),
    }


def evaluate(
    sales: pl.DataFrame,
    split: Split = DEVELOPMENT,
    features: list[str] | None = None,
    final: bool = False,
) -> dict[str, dict[str, float]]:
    split.check(final)
    data = dataset(sales, split)
    model = PriceModel(features) if features else PriceModel()
    model.fit(data["learn"], data["adjust"])
    test = data["test"]
    predictions = model.predict(test)
    sold_before = (test["earlier_sales"] > 0).to_numpy()
    results = {}
    for name, keep in (
        ("all homes", np.ones(test.height, bool)),
        ("sold before", sold_before),
        ("no earlier sale found", ~sold_before),
    ):
        if keep.any():
            results[name] = score(test.filter(pl.Series(keep)), *(p[keep] for p in predictions))
    return results
