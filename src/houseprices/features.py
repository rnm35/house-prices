"""What was knowable about a home's price before it sold.

The rule: an estimate for a sale in month M may only use sales up to month M-3, and never any after
the model was trained. Sales take about two months to be registered, so this is what a live site
would really have known. `tests/test_leakage.py` checks it.
"""

import polars as pl

from .months import last_full_quarter

REGISTRATION_LAG = 3  # months
MIN_SALES_FOR_LEVEL = 5
MIN_DAYS_BETWEEN_SALES = 30  # closer pairs are usually one sale recorded twice


def price_levels(sales: pl.DataFrame) -> pl.DataFrame:
    """Typical log price for each postcode area, home type and quarter."""
    return (
        sales.group_by("area", "type", "quarter")
        .agg(pl.col("y").median().alias("level"), pl.len().alias("n"))
        .filter(pl.col("n") >= MIN_SALES_FOR_LEVEL)
        .drop("n")
    )


def add_history(targets: pl.DataFrame, sales: pl.DataFrame, trained_to: int) -> pl.DataFrame:
    """Add each home's earlier sales, brought up to date using local price trends.

    `trained_to` is the last month the model may learn from.
    """
    c = pl.col
    if "row" not in targets.columns:
        targets = targets.with_row_index("row")
    targets = targets.with_columns(
        pl.min_horizontal(c("month") - REGISTRATION_LAG, pl.lit(trained_to)).alias("known_to")
    ).with_columns(last_full_quarter(c("known_to")).alias("known_quarter"))
    levels = price_levels(sales)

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


def add_neighbours(targets: pl.DataFrame, sales: pl.DataFrame, up_to: int) -> pl.DataFrame:
    """Add how nearby homes of the same type sold, against the local level, up to a fixed month.

    `up_to` should end a quarter and come before anything the model learns from.
    """
    c = pl.col
    if (up_to + 1) % 3:
        raise ValueError("up_to must be the last month of a quarter")
    old = sales.filter(c("month") <= up_to)
    old = old.join(price_levels(old), on=["area", "type", "quarter"]).with_columns(
        (c("y") - c("level")).alias("relative")
    )
    for place in ("postcode", "sector"):
        nearby = old.group_by(place, "type").agg(
            c("relative").mean().alias(f"{place}_relative"), pl.len().alias(f"{place}_sales")
        )
        targets = targets.join(nearby, on=[place, "type"], how="left", maintain_order="left")
    return targets
