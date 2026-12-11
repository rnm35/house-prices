"""The price model: a middle estimate and a range meant to be right 80% of the time."""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingRegressor

from .sales import HOME_TYPES

Array = np.ndarray[Any, np.dtype[np.float64]]
COVERAGE = 0.8
QUANTILES = (0.1, 0.5, 0.9)
FOLDS = 5
SETTINGS: dict[str, Any] = {
    "max_iter": 300, "learning_rate": 0.06, "max_leaf_nodes": 63, "min_samples_leaf": 50,
    "random_state": 0, "categorical_features": [0],
}  # fmt: skip

# Broad to narrow. The number is how strongly a small group is pulled towards the one above it.
PLACES: list[tuple[str, list[str], float]] = [
    ("kind", ["kind"], 1),
    ("district", ["district", "kind"], 10),
    ("outward", ["outward", "kind"], 8),
    ("sector", ["sector", "kind"], 5),
    ("street", ["street", "sector"], 3),
    ("postcode", ["postcode"], 2),
    ("postcode_kind", ["postcode", "kind"], 1.5),
]
HOME = ["type_code", "freehold", "is_flat"]
PLACE = [f"{p}_y" for p, _, _ in PLACES] + [f"{p}_n" for p, _, _ in PLACES]
NEIGHBOURS = [
    "level_now", "postcode_relative", "postcode_sales", "sector_relative", "sector_sales",
]  # fmt: skip
PREVIOUS = [
    "updated_last", "updated_mean", "last_relative", "last_y", "years_since", "last_was_new",
    "earlier_sales",
]  # fmt: skip
FEATURES = HOME + PLACE + NEIGHBOURS + PREVIOUS


def place_averages(learn: pl.DataFrame, apply: pl.DataFrame) -> pl.DataFrame:
    """Average log price around each home, starting nationally and narrowing to its postcode."""
    c = pl.col
    start = pl.lit(float(learn["y"].to_numpy().mean())).alias("_y")
    learn, apply = (
        d.with_columns(start, c("street").fill_null("?").alias("street")) for d in (learn, apply)
    )

    def narrow(d: pl.DataFrame, group: pl.DataFrame, keys: list[str], place: str) -> pl.DataFrame:
        return (
            d.join(group, on=keys, how="left", maintain_order="left")
            .with_columns(
                (c("_y") + c("_shift").fill_null(0)).alias("_y"), c(f"{place}_n").fill_null(0)
            )
            .with_columns(c("_y").alias(f"{place}_y"))
            .drop("_shift")
        )

    for place, keys, pull in PLACES:
        group = learn.group_by(keys).agg(
            ((c("y") - c("_y")).sum() / (pl.len() + pull)).alias("_shift"),
            pl.len().alias(f"{place}_n"),
        )
        learn, apply = narrow(learn, group, keys, place), narrow(apply, group, keys, place)
    return apply.drop("_y")


def own_averages(learn: pl.DataFrame) -> pl.DataFrame:
    """`place_averages` for the training sales, with no sale seeing its own price."""
    fold = np.random.default_rng(0).integers(0, FOLDS, learn.height)
    parts = [
        place_averages(learn.filter(pl.Series(fold != k)), learn.filter(pl.Series(fold == k)))
        for k in range(FOLDS)
    ]
    return pl.concat(parts)


def matrix(d: pl.DataFrame, features: list[str]) -> Array:
    codes = {home_type: float(i) for i, home_type in enumerate(HOME_TYPES)}
    d = d.with_columns(
        pl.col("type").replace_strict(codes, return_dtype=pl.Float64).alias("type_code"),
        (pl.col("tenure") == "F").alias("freehold"),
        (pl.col("saon").fill_null("") != "").alias("is_flat"),
    )
    return d.select(pl.col(features).cast(pl.Float64)).to_numpy()


def stretch(low: Array, high: Array, actual: Array) -> float:
    """How far to move both ends so the range holds `COVERAGE` of these sales."""
    miss = np.maximum(low - actual, actual - high)
    return float(np.quantile(miss, min(1.0, COVERAGE * (1 + 1 / len(miss)))))


@dataclass
class PriceModel:
    """Predicts log prices. Ranges are set separately for homes with and without an earlier sale."""

    features: list[str] = field(default_factory=lambda: list(FEATURES))
    parts: dict[float, HistGradientBoostingRegressor] = field(default_factory=dict)
    stretches: dict[bool, float] = field(default_factory=lambda: {True: 0.0, False: 0.0})

    def fit(self, learn: pl.DataFrame, adjust: pl.DataFrame) -> "PriceModel":
        x, y = matrix(learn, self.features), learn["y"].to_numpy()
        for q in QUANTILES:
            part = HistGradientBoostingRegressor(loss="quantile", quantile=q, **SETTINGS)
            self.parts[q] = part.fit(x, y)
        low, _, high = self._raw(adjust)
        sold_before, actual = self._sold_before(adjust), adjust["y"].to_numpy()
        for group in (True, False):
            m = sold_before == group
            if m.any():
                self.stretches[group] = stretch(low[m], high[m], actual[m])
        return self

    def predict(self, d: pl.DataFrame) -> tuple[Array, Array, Array]:
        """Low, middle and high log price for each home."""
        low, mid, high = self._raw(d)
        s = np.where(self._sold_before(d), self.stretches[True], self.stretches[False])
        return np.minimum(low - s, mid), mid, np.maximum(high + s, mid)

    def _raw(self, d: pl.DataFrame) -> tuple[Array, Array, Array]:
        x = matrix(d, self.features)
        low, mid, high = (np.asarray(self.parts[q].predict(x)) for q in QUANTILES)
        return low, mid, high

    @staticmethod
    def _sold_before(d: pl.DataFrame) -> Any:
        return (d["earlier_sales"] > 0).to_numpy()
