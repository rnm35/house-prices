"""Read HM Land Registry Price Paid Data and keep ordinary home sales."""

from pathlib import Path

import polars as pl

from .months import month_of

RAW_COLUMNS = [
    "id", "price", "date", "postcode", "type", "new", "tenure", "paon", "saon", "street",
    "locality", "town", "district", "county", "category", "status",
]  # fmt: skip
HOME_TYPES = ["D", "S", "T", "F"]  # detached, semi-detached, terraced, flat
MIN_PRICE = 1000  # below this, the record isn't a real sale price


def read_raw(path: Path) -> pl.LazyFrame:
    """The official CSV, which has no header row."""
    raw = pl.scan_csv(path, has_header=False, infer_schema=False, new_columns=RAW_COLUMNS)
    return raw.with_columns(
        pl.col("price").cast(pl.Int64), pl.col("date").str.slice(0, 10).str.to_date()
    )


def ordinary_sales(raw: pl.LazyFrame) -> pl.LazyFrame:
    """Standard sales of one home, with a postcode. Drops repossessions, bulk and other sales."""
    return raw.filter(
        (pl.col("category") == "A")
        & pl.col("type").is_in(HOME_TYPES)
        & (pl.col("postcode").fill_null("") != "")
        & (pl.col("price") >= MIN_PRICE)
    ).select(
        "id", "price", "date", "postcode", "type", "new", "tenure", "paon", "saon", "street",
        "district", "county",
    )  # fmt: skip


def prepare(source: Path, target: Path) -> None:
    ordinary_sales(read_raw(source)).sink_parquet(target)


def add_keys(sales: pl.DataFrame) -> pl.DataFrame:
    """Add the log price, dates as numbers, and the areas a home belongs to."""
    c = pl.col
    blank = [c(name).fill_null("") for name in ("paon", "saon", "street")]
    sales = sales.sort("id").with_columns(
        c("price").cast(pl.Float64).log().alias("y"),
        month_of(c("date")).alias("month"),
        c("postcode").str.extract(r"^([A-Z]+)").alias("area"),
        c("postcode").str.split(" ").list.first().alias("outward"),
        c("postcode").str.head(-2).alias("sector"),
        # Without a house number or name, different homes would look like the same one.
        pl.when(c("paon").fill_null("") != "")
        .then(pl.concat_str(c("postcode"), *blank, separator="|"))
        .alias("home"),
        (c("type") + c("tenure")).alias("kind"),
    )
    return sales.with_columns((c("month") // 3).alias("quarter"))
