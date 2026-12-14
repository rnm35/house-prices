"""Train on the past, then score on later sales."""

from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import polars as pl

from .features import (
    NEARBY_MONTHS,
    REGISTRATION_LAG,
    add_history,
    add_nearby,
    add_neighbours,
    add_trends,
    nearby_pool,
    price_levels,
)
from .model import PriceModel, own_averages, place_averages
from .months import month_index

MIN_FOR_COUNTY = 500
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


# The newest period is missing many sales that take longest to register, so also use an older one.
DEVELOPMENT = {
    "Jul-Aug 2025": Split("2024-01", "2025-05", "2025-07", "2025-08"),
    "Jul-Aug 2026": Split("2025-01", "2026-05", "2026-07", "2026-08"),
}


def dataset(sales: pl.DataFrame, split: Split) -> dict[str, pl.DataFrame]:
    """Existing homes sold in each period, with everything known about them beforehand."""
    a, b, c, d = (month_index(m) for m in vars(split).values())
    homes = sales.filter((pl.col("new") == "N") & pl.col("month").is_between(a, d))
    homes = add_features(homes, sales, split)
    learn, adjust, test = (
        homes.filter(pl.col("month").is_between(x, y - 1)) for x, y in ((a, b), (b, c), (c, d + 1))
    )
    return {
        "learn": own_averages(learn),
        "adjust": place_averages(learn, adjust),
        "test": place_averages(learn, test),
    }


class Model(Protocol):
    """Anything that can be trained, then give a low, middle and high log price."""

    def fit(self, learn: pl.DataFrame, adjust: pl.DataFrame) -> Any: ...

    def predict(self, d: pl.DataFrame) -> tuple[Any, Any, Any]: ...


def add_features(
    homes: pl.DataFrame,
    sales: pl.DataFrame,
    split: Split,
    levels: pl.DataFrame | None = None,
    pool: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Everything known about each home before its sale, as the model trained on `split` sees it.

    Place averages are added separately, as they depend on which sales the model learns from.
    `levels` and `pool` can be worked out beforehand from every sale (see `pool_since`), so
    `sales` need only hold the homes' own areas and districts.
    """
    a, b = month_index(split.learn_from), month_index(split.adjust_from)
    levels = price_levels(sales) if levels is None else levels
    homes = add_history(homes, sales, trained_to=b - 1, levels=levels)
    # The last whole quarter known to the very first training sale.
    neighbours_to = (a - REGISTRATION_LAG + 1) // 3 * 3 - 1
    homes = add_neighbours(homes, sales, neighbours_to, levels)
    homes = add_trends(homes, sales)
    if pool is None:
        pool = nearby_pool(sales, pool_since(split), levels)
    return add_nearby(homes, pool, levels)


def pool_since(split: Split) -> int:
    """The first month of sales the nearby facts compare with."""
    return month_index(split.learn_from) - REGISTRATION_LAG - NEARBY_MONTHS + 1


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
    split: Split,
    model: Model | None = None,
    final: bool = False,
) -> dict[str, dict[str, float]]:
    """Score all homes together, then in smaller groups."""
    split.check(final)
    data = dataset(sales, split)
    test = data["test"]
    model = model or PriceModel()
    model.fit(data["learn"], data["adjust"])
    low, mid, high = model.predict(test)

    before, kind = (test["earlier_sales"] > 0).to_numpy(), test["type"].to_numpy()
    estimate = np.exp(mid)
    keep = {
        "all homes": np.ones(test.height, bool),
        "sold before": before,
        "no earlier sale found": ~before,
        "detached": kind == "D",
        "semi-detached": kind == "S",
        "terraced": kind == "T",
        "flat": kind == "F",
        # By estimate, not real price: homes that sold for little are more often overestimated.
        "estimate under 150k": estimate < 150_000,
        "estimate 150k-300k": (estimate >= 150_000) & (estimate < 300_000),
        "estimate 300k-600k": (estimate >= 300_000) & (estimate < 600_000),
        "estimate over 600k": estimate >= 600_000,
    }
    counties = test["county"].fill_null("").to_numpy()
    for county in sorted(set(counties)):
        mine = counties == county
        if mine.sum() >= MIN_FOR_COUNTY:
            keep[f"county: {county}"] = mine
    return {
        name: score(test.filter(pl.Series(m)), low[m], mid[m], high[m])
        for name, m in keep.items()
        if m.any()
    }
