"""The price model: a middle estimate and a range meant to be right 80% of the time."""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingRegressor

from .features import NEARBY
from .sales import HOME_TYPES

Array = np.ndarray[Any, np.dtype[np.float64]]
COVERAGE = 0.8
QUANTILES = (0.1, 0.5, 0.9)
FOLDS = 5
MIN_FOR_OWN_STRETCH = 200
SETTINGS: dict[str, Any] = {
    "max_iter": 800, "learning_rate": 0.05, "max_leaf_nodes": 127, "min_samples_leaf": 50,
    "l2_regularization": 5, "max_features": 0.5, "random_state": 0, "categorical_features": [0],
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
TREND = ["updated_outward", "updated_district"]
FEATURES = HOME + PLACE + NEIGHBOURS + PREVIOUS + TREND + NEARBY + ["east", "north"]
# Prices are given to the model as a difference from the simple guess.
PRICES = {f"{p}_y" for p, _, _ in PLACES} | {
    "level_now", "updated_last", "updated_mean", "near_10", "near_30", *TREND,
}  # fmt: skip


def place_averages(
    learn: pl.DataFrame, apply: pl.DataFrame, national: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Average log price around each home, starting nationally and narrowing to its postcode.

    `national` (log price `y` and `kind` of every training sale) lets `learn` be one region only:
    the first, national, level then comes from it, so the answers are unchanged.
    """
    c = pl.col
    base = learn
    if national is not None:  # match how `kind` is stored, as text or categories
        base = national.with_columns(c("kind").cast(learn.schema["kind"]))
    start = pl.lit(float(base["y"].to_numpy().mean())).alias("_y")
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

    for level, (place, keys, pull) in enumerate(PLACES):
        source = base.with_columns(start) if level == 0 and national is not None else learn
        group = source.group_by(keys).agg(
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


def simple_guess(d: pl.DataFrame) -> Array:
    """The home's last price brought up to date or, failing that, the local average."""
    return d.select(pl.coalesce("updated_last", "postcode_kind_y")).to_numpy()[:, 0]


def matrix(d: pl.DataFrame, features: list[str]) -> Array:
    codes = {home_type: float(i) for i, home_type in enumerate(HOME_TYPES)}
    columns = d.with_columns(
        pl.col("type").replace_strict(codes, return_dtype=pl.Float64).alias("type_code"),
        (pl.col("tenure") == "F").alias("freehold"),
        (pl.col("saon").fill_null("") != "").alias("is_flat"),
    )
    x = columns.select(pl.col(features).cast(pl.Float64)).to_numpy(writable=True)
    is_price = [f in PRICES for f in features]
    x[:, is_price] -= simple_guess(d)[:, None]
    return x


def stretch(low: Array, high: Array, actual: Array) -> float:
    """How far to move both ends so the range holds `COVERAGE` of these sales."""
    miss = np.maximum(low - actual, actual - high)
    return float(np.quantile(miss, min(1.0, COVERAGE * (1 + 1 / len(miss)))))


def groups(d: pl.DataFrame) -> list[tuple[str, bool]]:
    """Homes that share a range width: by type, and whether an earlier sale is known."""
    return list(zip(d["type"], (d["earlier_sales"] > 0), strict=True))


@dataclass
class RangeSetter:
    """Widens or narrows a model's ranges until they're right as often as they should be."""

    stretches: dict[tuple[str, bool], float] = field(default_factory=dict)
    usual: float = 0.0

    def fit(self, d: pl.DataFrame, low: Array, mid: Array, high: Array) -> None:
        actual, group = d["y"].to_numpy(), groups(d)
        self.usual = stretch(low, high, actual)
        for g in set(group):
            m = np.array([other == g for other in group])
            if m.sum() >= MIN_FOR_OWN_STRETCH:
                self.stretches[g] = stretch(low[m], high[m], actual[m])

    def to_dict(self) -> dict[str, Any]:
        named = {f"{kind}|{int(before)}": v for (kind, before), v in self.stretches.items()}
        return {"usual": self.usual, "by_type_and_sold_before": named}

    @classmethod
    def from_dict(cls, saved: dict[str, Any]) -> "RangeSetter":
        stretches = {}
        for name, v in saved["by_type_and_sold_before"].items():
            kind, before = name.split("|")
            stretches[(kind, before == "1")] = v
        return cls(stretches, saved["usual"])

    def apply(
        self, d: pl.DataFrame, low: Array, mid: Array, high: Array
    ) -> tuple[Array, Array, Array]:
        s = np.array([self.stretches.get(g, self.usual) for g in groups(d)])
        return np.minimum(low - s, mid), mid, np.maximum(high + s, mid)


@dataclass
class PriceModel:
    """Predicts log prices, by learning how far off a simple guess usually is."""

    features: list[str] = field(default_factory=lambda: list(FEATURES))
    settings: dict[str, Any] = field(default_factory=lambda: dict(SETTINGS))
    parts: dict[float, HistGradientBoostingRegressor] = field(default_factory=dict)
    ranges: RangeSetter = field(default_factory=RangeSetter)

    def fit(self, learn: pl.DataFrame, adjust: pl.DataFrame) -> "PriceModel":
        x, y = matrix(learn, self.features), learn["y"].to_numpy() - simple_guess(learn)
        for q in QUANTILES:
            part = HistGradientBoostingRegressor(loss="quantile", quantile=q, **self.settings)
            self.parts[q] = part.fit(x, y)
        self.ranges.fit(adjust, *self._raw(adjust))
        return self

    def predict(self, d: pl.DataFrame) -> tuple[Array, Array, Array]:
        """Low, middle and high log price for each home."""
        return self.ranges.apply(d, *self._raw(d))

    def _raw(self, d: pl.DataFrame) -> tuple[Array, Array, Array]:
        x, guess = matrix(d, self.features), simple_guess(d)
        low, mid, high = (np.asarray(self.parts[q].predict(x)) + guess for q in QUANTILES)
        return low, mid, high
