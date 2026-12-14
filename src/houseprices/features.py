"""What was knowable about a home's price before it sold.

The rule: an estimate for a sale in month M may only use sales up to month M-3, and never any after
the model was trained. Sales take about two months to be registered, so this is what a live site
would really have known. `tests/test_leakage.py` checks it.
"""

import numpy as np
import polars as pl
from scipy.spatial import KDTree

from .months import last_full_quarter

REGISTRATION_LAG = 3  # months
MIN_SALES_FOR_LEVEL = 5
MIN_SALES_FOR_TREND = 20
NEARBY_MONTHS = 24
NEARBY_SALES = 30
MIN_DAYS_BETWEEN_SALES = 30  # closer pairs are usually one sale recorded twice


def price_levels(sales: pl.DataFrame) -> pl.DataFrame:
    """Typical log price for each postcode area, home type and quarter."""
    return (
        sales.group_by("area", "type", "quarter")
        .agg(pl.col("y").median().alias("level"), pl.len().alias("n"))
        .filter(pl.col("n") >= MIN_SALES_FOR_LEVEL)
        .drop("n")
    )


def add_history(
    targets: pl.DataFrame, sales: pl.DataFrame, trained_to: int, levels: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Add each home's earlier sales, brought up to date using local price trends.

    `trained_to` is the last month the model may learn from. `levels` are the `price_levels` of
    `sales`, if already worked out, perhaps from more sales than are given here.
    """
    c = pl.col
    if "row" not in targets.columns:
        targets = targets.with_row_index("row")
    targets = targets.with_columns(
        pl.min_horizontal(c("month") - REGISTRATION_LAG, pl.lit(trained_to)).alias("known_to")
    ).with_columns(last_full_quarter(c("known_to")).alias("known_quarter"))
    levels = price_levels(sales) if levels is None else levels

    earlier = sales.select(
        "home", "area",
        c("type").alias("then_type"), c("date").alias("then_date"), c("month").alias("then_month"),
        c("quarter").alias("then_quarter"), c("y").alias("then_y"), c("new").alias("then_new"),
    )  # fmt: skip
    history = (
        targets.select("row", "home", "date", "known_to", "known_quarter")
        .join(earlier, on="home")
        .filter(
            (c("then_month") <= c("known_to"))
            & (c("then_date") < c("date") - pl.duration(days=MIN_DAYS_BETWEEN_SALES))
        )
        # A part-finished quarter would include sales that hadn't happened yet.
        .with_columns(pl.min_horizontal("then_quarter", "known_quarter").alias("then_quarter"))
        .join(
            levels,
            left_on=["area", "then_type", "then_quarter"],
            right_on=["area", "type", "quarter"],
        )
        .with_columns((c("then_y") - c("level")).alias("relative"))
        .sort("row", "then_date", "then_y")
        .group_by("row", maintain_order=True)
        .agg(
            c("relative").last().alias("last_relative"),
            c("relative").mean().alias("mean_relative"),
            c("then_y").last().alias("last_y"),
            c("then_date").last().alias("last_date"),
            (c("then_new").last() == "Y").cast(pl.Float64).alias("last_was_new"),
            pl.len().alias("earlier_sales"),
        )
    )
    now = levels.rename({"quarter": "known_quarter", "level": "level_now"})
    return (
        targets.join(history, on="row", how="left", maintain_order="left")
        .join(now, on=["area", "type", "known_quarter"], how="left", maintain_order="left")
        .with_columns(
            (c("level_now") + c("last_relative")).alias("updated_last"),
            (c("level_now") + c("mean_relative")).alias("updated_mean"),
            ((c("date") - c("last_date")).dt.total_days() / 365.25).alias("years_since"),
            c("earlier_sales").fill_null(0),
        )
    )


def add_neighbours(
    targets: pl.DataFrame, sales: pl.DataFrame, up_to: int, levels: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Add how nearby homes of the same type sold, against the local level, up to a fixed month.

    `up_to` should end a quarter and come before anything the model learns from.
    """
    c = pl.col
    if (up_to + 1) % 3:
        raise ValueError("up_to must be the last month of a quarter")
    old = sales.filter(c("month") <= up_to)
    # Every quarter up to `up_to` is complete, so its levels are the same from all sales.
    old = old.join(
        price_levels(old) if levels is None else levels, on=["area", "type", "quarter"]
    ).with_columns((c("y") - c("level")).alias("relative"))
    for place in ("postcode", "sector"):
        nearby = old.group_by(place, "type").agg(
            c("relative").mean().alias(f"{place}_relative"), pl.len().alias(f"{place}_sales")
        )
        targets = targets.join(nearby, on=[place, "type"], how="left", maintain_order="left")
    return targets


def yearly_level(sales: pl.DataFrame, place: str) -> pl.DataFrame:
    """Average log price over the four quarters ending at each quarter."""
    c = pl.col
    g = sales.group_by(place, "type", "quarter").agg(c("y").sum().alias("s"), pl.len().alias("n"))
    g = pl.concat([g.with_columns(c("quarter") + k) for k in range(4)])
    g = g.group_by(place, "type", "quarter").agg(c("s").sum(), c("n").sum())
    g = g.filter(c("n") >= MIN_SALES_FOR_TREND)
    return g.select(place, "type", "quarter", (c("s") / c("n")).alias("level"))


def add_trends(targets: pl.DataFrame, sales: pl.DataFrame) -> pl.DataFrame:
    """Bring each home's last price up to date using closer, slower-moving local trends.

    Needs the columns added by `add_history`.
    """
    c = pl.col
    last = (c("last_date").dt.year().cast(pl.Int32) * 4) + (c("last_date").dt.month() - 1) // 3
    targets = targets.with_columns(
        pl.min_horizontal(last, "known_quarter").cast(pl.Int32).alias("_last_quarter")
    )
    for place in ("outward", "district"):
        level = yearly_level(sales, place).with_columns(c("quarter").cast(pl.Int32))
        for name, quarter in (("_now", "known_quarter"), ("_then", "_last_quarter")):
            targets = targets.with_columns(c(quarter).cast(pl.Int32)).join(
                level.rename({"quarter": quarter, "level": name}),
                on=[place, "type", quarter],
                how="left",
                maintain_order="left",
            )
        targets = targets.with_columns(
            (c("last_y") + c("_now") - c("_then")).alias(f"updated_{place}")
        ).drop("_now", "_then")
    return targets.drop("_last_quarter")


def nearby_pool(
    sales: pl.DataFrame, since: int, levels: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Existing-home sales to compare with, and how each did against its own updated last price.

    Each sale needs only its own home's earlier sales, so pools from separate areas can be joined.
    """
    recent = sales.filter(
        (pl.col("month") >= since) & (pl.col("new") == "N") & pl.col("east").is_not_null()
    )
    newest = recent["month"].max()
    assert isinstance(newest, int)
    pool = add_history(recent, sales, trained_to=newest, levels=levels)
    return pool.select(
        "month", "quarter", "type", "area", "y", "east", "north",
        (pl.col("y") - pl.col("updated_last")).alias("drift"),
    )  # fmt: skip


def add_nearby(targets: pl.DataFrame, pool: pl.DataFrame, levels: pl.DataFrame) -> pl.DataFrame:
    """Add what the closest recent sales of the same type suggest. Needs `add_history` columns."""
    c = pl.col
    found = []
    for (known_to, home_type), group in targets.group_by("known_to", "type"):
        assert isinstance(known_to, int)
        quarter = (known_to + 1) // 3 - 1
        now = levels.filter(c("quarter") == quarter).select("area", "type", c("level").alias("now"))
        near = (
            pool.filter(
                c("month").is_between(known_to - NEARBY_MONTHS + 1, known_to)
                & (c("type") == home_type)
            )
            .with_columns(pl.min_horizontal("quarter", pl.lit(quarter)).alias("quarter"))
            .join(levels, on=["area", "type", "quarter"])
            .join(now, on=["area", "type"])
            .with_columns((c("y") - c("level") + c("now")).alias("price_now"))
            .sort("east", "north", "month", "y")
        )
        homes = group.filter(c("east").is_not_null())
        if near.height < 100 or homes.is_empty():
            continue
        places = homes.select("east", "north").to_numpy()
        metres, i = _closest(near, places)
        price, weight = near["price_now"].to_numpy()[i], 1 / (metres + 50)
        ten = slice(None), slice(10)
        columns = {
            "row": homes["row"],
            "near_10": (price[ten] * weight[ten]).sum(1) / weight[ten].sum(1),
            "near_30": (price * weight).sum(1) / weight.sum(1),
            "near_spread": price.std(1),
            "near_km": metres[:, 9] / 1000,
        }
        sold_before = near.filter(c("drift").is_not_null())
        if sold_before.height >= 100:
            _, i = _closest(sold_before, places)
            columns["near_drift"] = np.median(sold_before["drift"].to_numpy()[i], axis=1)
        found.append(pl.DataFrame(columns))
    empty = pl.DataFrame(schema={"row": targets.schema["row"]} | dict.fromkeys(NEARBY, pl.Float64))
    nearby = pl.concat([empty, *found], how="diagonal_relaxed")
    return targets.join(nearby, on="row", how="left", maintain_order="left")


NEARBY = ["near_10", "near_30", "near_spread", "near_km", "near_drift"]


def _closest(sales: pl.DataFrame, places: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    tree = KDTree(sales.select("east", "north").to_numpy())
    metres, i = tree.query(places, k=NEARBY_SALES, workers=-1)
    return np.asarray(metres), np.asarray(i)
