"""Made-up sales with a known pattern, so tests need no downloads."""

from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from houseprices.sales import add_keys


def made_up_sales(homes: int = 1200, seed: int = 1) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for h in range(homes):
        town = int(rng.integers(0, 4))
        street = int(rng.integers(0, 6))
        kind = "DSTF"[int(rng.integers(0, 4))]
        hidden_quality = rng.normal(0, 0.4)  # only a previous sale reveals this
        base = 11.8 + 0.25 * town + 0.1 * "FTSD".index(kind) + hidden_quality
        day = date(2016, 1, 1) + timedelta(days=int(rng.integers(0, 1500)))
        while day < date(2026, 9, 1):
            years = (day - date(2016, 1, 1)).days / 365.25
            rows.append(
                {
                    "id": f"{len(rows):08d}",
                    "price": int(np.exp(base + 0.04 * years + rng.normal(0, 0.05))),
                    "date": day,
                    "postcode": f"ZZ{town + 1} {street + 1}AA",
                    "type": kind,
                    "new": "N",
                    "tenure": "L" if kind == "F" else "F",
                    "paon": str(h),
                    "saon": "FLAT 1" if kind == "F" else "",
                    "street": f"STREET {street}",
                    "district": f"DISTRICT {town}",
                    "county": "COUNTY",
                }
            )
            day += timedelta(days=int(rng.integers(40, 1400)))  # some resell within months
    return pl.DataFrame(rows)


def add_locations(sales: pl.DataFrame) -> pl.DataFrame:
    """Made-up positions, worked out from the digits in each postcode."""
    number = pl.col("postcode").str.extract_all(r"\d").list.eval(pl.element().cast(pl.Float64))
    return sales.with_columns(
        (number.list.get(0) * 10_000).alias("east"), (number.list.get(1) * 500).alias("north")
    )


@pytest.fixture(scope="session")
def sales() -> pl.DataFrame:
    return add_locations(add_keys(made_up_sales()))
