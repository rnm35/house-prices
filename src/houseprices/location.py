"""Where postcodes are, from Ordnance Survey's Code-Point Open."""

import zipfile
from pathlib import Path

import polars as pl

NO_LOCATION = 90  # Ordnance Survey's code for a postcode it couldn't place


def read_postcodes(source: Path) -> pl.DataFrame:
    """Postcode and position in metres, from the official zip file."""
    with zipfile.ZipFile(source) as z:
        parts = [
            pl.read_csv(z.read(name), has_header=False, infer_schema=False).select(
                pl.nth(0).str.replace_all(" ", "").alias("postcode_key"),
                pl.nth(1).cast(pl.Int32).alias("quality"),
                pl.nth(2).cast(pl.Float64).alias("east"),
                pl.nth(3).cast(pl.Float64).alias("north"),
            )
            for name in sorted(z.namelist())
            if "/CSV/" in name and name.endswith(".csv")
        ]
    return pl.concat(parts).filter(pl.col("quality") < NO_LOCATION).drop("quality")


def add_location(sales: pl.DataFrame, postcodes: pl.DataFrame) -> pl.DataFrame:
    key = pl.col("postcode").str.replace_all(" ", "").alias("postcode_key")
    return (
        sales.with_columns(key)
        .join(postcodes, on="postcode_key", how="left", maintain_order="left")
        .drop("postcode_key")
    )
