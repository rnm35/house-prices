"""The home page's map: every postcode district's median sale price over the last year, as dots
at the district's middle, written as a small JSON file the site serves itself."""

import json
from datetime import timedelta
from pathlib import Path

import polars as pl

WIDTH = 1000  # the map's width in its own units; the height follows the shape
FEWEST = 10  # sales a district needs in the year to get a median


def districts(sales: pl.DataFrame, postcodes: pl.DataFrame) -> tuple[pl.DataFrame, dict]:
    """Each district's median price and sales over the year to the latest sale, placed at the
    middle of its postcodes (British National Grid metres)."""
    latest = sales["date"].max()
    start = latest - timedelta(days=365)  # type: ignore[operator]
    recent = (
        sales.filter(pl.col("date") > start, pl.col("postcode").is_not_null())
        .with_columns(district=pl.col("postcode").str.split(" ").list.first())
        .group_by("district")
        .agg(median=pl.col("price").median(), sales=pl.len())
        .filter(pl.col("sales") >= FEWEST)
    )
    middles = (
        postcodes.with_columns(
            district=pl.col("postcode_key").str.slice(0, pl.col("postcode_key").str.len_chars() - 3)
        )
        .group_by("district")
        .agg(east=pl.col("east").mean(), north=pl.col("north").mean())
    )
    found = recent.join(middles, on="district").sort("district")
    return found, {"from": str(start + timedelta(days=1)), "to": str(latest)}  # type: ignore[operator]


def write(sales_file: Path, postcodes_file: Path, out: Path) -> dict:
    found, period = districts(pl.read_parquet(sales_file), pl.read_parquet(postcodes_file))
    west, east = found["east"].min(), found["east"].max()
    south, north = found["north"].min(), found["north"].max()
    scale = WIDTH / (east - west)  # type: ignore[operator]
    height = round((north - south) * scale)  # type: ignore[operator]
    # Five shades, each with a fifth of the districts, so the whole range of colours is used.
    bands = [round(found["median"].quantile(q, "nearest")) for q in (0.2, 0.4, 0.6, 0.8)]  # type: ignore[arg-type]
    rows = [
        [d, round((e - west) * scale), round((north - n) * scale), round(m), s]  # type: ignore[operator]
        for d, e, n, m, s in found.select(
            "district", "east", "north", "median", "sales"
        ).iter_rows()
    ]
    answer = {**period, "width": WIDTH, "height": height, "bands": bands, "districts": rows}
    out.write_text(json.dumps(answer, separators=(",", ":")), encoding="utf-8")
    return {**period, "districts": len(rows), "bands": bands, "bytes": out.stat().st_size}
