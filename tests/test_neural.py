"""The Keras model, kept tiny so it trains in seconds."""

import numpy as np
import polars as pl
import pytest

from houseprices.evaluate import DEVELOPMENT, dataset, score
from houseprices.model import simple_guess
from houseprices.neural import SETTINGS, NeuralModel

TINY = SETTINGS | {"layers": (32,), "batch": 64, "rate": 3e-3, "max_epochs": 15}


@pytest.fixture(scope="module")
def data(sales: pl.DataFrame) -> dict[str, pl.DataFrame]:
    return dataset(sales, DEVELOPMENT["Jul-Aug 2026"])


@pytest.fixture(scope="module")
def model(data: dict[str, pl.DataFrame]) -> NeuralModel:
    return NeuralModel(settings=TINY).fit(data["learn"], data["adjust"])


def test_it_beats_the_simple_guess(model: NeuralModel, data: dict[str, pl.DataFrame]) -> None:
    test = data["test"]
    guess = simple_guess(test)
    result = score(test, *model.predict(test))
    assert result["typical_miss"] < score(test, guess, guess, guess)["typical_miss"]
    assert 0.6 < result["range_right"] <= 1


def test_the_range_surrounds_the_estimate(
    model: NeuralModel, data: dict[str, pl.DataFrame]
) -> None:
    low, mid, high = model.predict(data["test"])
    assert (low <= mid).all() and (mid <= high).all()


def test_unseen_areas_and_missing_values_still_get_an_estimate(
    model: NeuralModel, data: dict[str, pl.DataFrame]
) -> None:
    strange = data["test"].with_columns(
        pl.lit("ZZ99 9").alias("sector"),
        pl.lit("ZZ99").alias("outward"),
        pl.lit("NOWHERE").alias("district"),
        pl.lit(None, pl.Float64).alias("east"),
        pl.lit(None, pl.Float64).alias("near_30"),
    )
    for part in model.predict(strange):
        assert np.isfinite(part).all()


def test_an_estimate_cannot_see_the_real_price(
    model: NeuralModel, data: dict[str, pl.DataFrame]
) -> None:
    test = data["test"]
    changed = test.with_columns(pl.col("y") + 5, pl.col("price") * 100)
    for before, after in zip(model.predict(test), model.predict(changed), strict=True):
        assert np.allclose(before, after)
