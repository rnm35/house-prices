"""Work out every home's facts as of one month and load them into PostgreSQL for the C# API.

The facts come from the same code the model was trained and tested with, so the API sees exactly
what the evaluation saw. Estimates are as of the last test month of the model's training split.
"""

import io
import json
import os
from datetime import date
from pathlib import Path
from typing import Any, cast

import polars as pl

from .evaluate import Split, add_features
from .features import REGISTRATION_LAG
from .location import add_location
from .model import FEATURES, place_averages
from .months import month_index, month_of
from .sales import add_keys

SALE_COLUMNS = ["postcode", "type", "tenure", "paon", "saon", "street", "district", "county"]
AREAS = ["area", "outward", "sector", "kind"]
RECENT_MONTHS = 24  # sales kept for "similar sales nearby"
DERIVED = {"type_code", "freehold", "is_flat"}  # worked out by the API from the address details
SCHEMA = Path(__file__).with_name("schema.sql")
Counties = list[str] | None
EDGE_METRES = 10_000  # also load areas this close, so nearby sales across the boundary are found
AREA = pl.col("postcode").str.extract(r"^([A-Z]+)")


def slim(sales: pl.DataFrame) -> pl.DataFrame:
    """Store repeated text once, to cut memory a lot. Results are unchanged."""
    text = [c for c, t in sales.schema.items() if t == pl.String and c != "id"]
    return sales.with_columns(pl.col(text).cast(pl.Categorical))


def in_counties(sales: pl.LazyFrame | pl.DataFrame, counties: list[str]) -> pl.Expr:
    """Postcodes whose latest sale is in these counties. Older sales can use old county names."""
    c = pl.col
    latest = sales.lazy().sort("date").group_by("postcode").agg(c("county").last())
    found = latest.filter(c("county").cast(pl.String).is_in(counties)).select("postcode").collect()
    return c("postcode").cast(pl.String).is_in(found["postcode"].cast(pl.String).implode())


def region_areas(source: Path, postcodes: pl.DataFrame, counties: list[str]) -> list[str]:
    """Postcode areas to load so every fact about homes in these counties comes out the same.

    Whole areas, because local price levels are worked out per area; every area of the counties'
    districts, for district trends; and areas near the counties, for nearby sales. Homes in
    areas left out, such as a rare mislabelled postcode, are left out too.
    """
    c = pl.col
    sales = pl.scan_parquet(source)
    inside = sales.filter(in_counties(sales, counties)).select("postcode", "district").unique()
    districts = inside.select("district").unique().collect()["district"]
    areas = set(
        sales.filter(c("district").is_in(districts)).select(AREA).unique().collect()["postcode"]
    )
    keys = inside.select(c("postcode").str.replace_all(" ", "").alias("postcode_key")).collect()
    placed = keys.join(postcodes, on="postcode_key")
    box = pl.lit(True)
    for axis in ("east", "north"):
        # The middle 99.8%: a few mislabelled postcodes would stretch the box across England.
        low, high = (float(placed[axis].quantile(q) or 0) for q in (0.001, 0.999))
        box = box & c(axis).is_between(low - EDGE_METRES, high + EDGE_METRES)
    near = postcodes.filter(box).select(c("postcode_key").str.extract(r"^([A-Z]+)"))
    return sorted((areas | set(near["postcode_key"])) - {None})


def read_region(source: Path, postcodes: pl.DataFrame, areas: list[str]) -> pl.DataFrame:
    """Sales in these postcode areas, ready for `homes_as_of`."""
    sales = pl.scan_parquet(source).filter(AREA.is_in(areas)).collect()
    return slim(add_location(add_keys(sales), postcodes))


def national_learn(source: Path, split: Split) -> pl.DataFrame:
    """Log price and kind of every training sale in the country, for `place_averages`."""
    c = pl.col
    first, last = month_index(split.learn_from), month_index(split.adjust_from) - 1
    return (
        pl.scan_parquet(source)
        .filter((c("new") == "N") & month_of(c("date")).is_between(first, last))
        .select(
            c("price").cast(pl.Float64).log().alias("y"), (c("type") + c("tenure")).alias("kind")
        )
        .collect()
    )


def as_of(split: Split) -> tuple[int, date]:
    """The month estimates are made for, and the day they're dated."""
    month = month_index(split.test_to)
    return month, date(month // 12, month % 12 + 1, 15)


def homes_as_of(
    sales: pl.DataFrame,
    split: Split,
    counties: Counties = None,
    national: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One row per known home, with its facts as of the split's last test month.

    Only homes that had sold by then are included, so later sales can't reveal that a home exists.
    """
    month, day = as_of(split)
    c = pl.col
    known = sales.filter(c("home").is_not_null() & (c("month") <= month))
    latest = known.sort("date", "id").group_by("home", maintain_order=True).last()
    if counties:
        latest = latest.filter(in_counties(sales, counties))
    homes = latest.select(
        "home",
        *SALE_COLUMNS,
        *AREAS,
        "east",
        "north",
        pl.lit(day).alias("date"),
        pl.lit(month).alias("month"),
        pl.lit(month // 3).alias("quarter"),
        pl.lit("N").alias("new"),
        pl.lit(None, pl.Float64).alias("y"),
    )
    homes = add_features(homes, sales, split)
    first, last = month_index(split.learn_from), month_index(split.adjust_from) - 1
    learn = sales.filter((c("new") == "N") & c("month").is_between(first, last))
    return place_averages(learn, homes, national)


def recent_sales(sales: pl.DataFrame, split: Split, counties: Counties = None) -> pl.DataFrame:
    """Sales registered by the estimate date, for showing similar homes nearby."""
    known_to = as_of(split)[0] - REGISTRATION_LAG
    c = pl.col
    recent = sales.filter(c("month").is_between(known_to - RECENT_MONTHS + 1, known_to))
    if counties:
        recent = recent.filter(in_counties(sales, counties))
    return recent.select("id", "price", "date", *SALE_COLUMNS, "new", "east", "north")


def numeric_facts() -> list[str]:
    return [f for f in FEATURES if f not in DERIVED]


def schema() -> str:
    columns = ",\n    ".join(f"{f} double precision" for f in numeric_facts())
    return SCHEMA.read_text(encoding="utf-8").replace("{FACTS}", columns)


def load(homes: pl.DataFrame, recent: pl.DataFrame, about: dict[str, Any], dsn: str = "") -> None:
    """Replace the database's homes and recent sales in one transaction.

    With no `dsn`, uses DATABASE_URL or the PG* environment settings. With READER_PASSWORD set,
    also makes (or updates) the read-only `reader` user the site connects as.
    """
    import psycopg

    facts = numeric_facts()
    rows = homes.select(
        "home", *SALE_COLUMNS, "outward", "sector", "last_date",  # east, north: facts
        *[pl.col(f).cast(pl.Float64) for f in facts],
    )  # fmt: skip
    with psycopg.connect(dsn or os.environ.get("DATABASE_URL", "")) as db:
        cur = cast(
            Any, db.cursor()
        )  # the schema is built at run time, which psycopg's types reject
        cur.execute(schema())
        _copy(cur, "homes", rows)
        _copy(cur, "recent_sales", recent)
        for table in ("homes", "recent_sales"):
            cur.execute(
                f"update {table} set place = ST_SetSRID(ST_MakePoint(east, north), 27700) "
                "where east is not null"
            )
        cur.executemany(
            "insert into about (key, value) values (%s, %s)",
            [(k, json.dumps(v, default=str)) for k, v in about.items()],
        )
        cur.execute("analyze homes; analyze recent_sales")
        if password := os.environ.get("READER_PASSWORD"):
            grant_reader(cur, password)


def grant_reader(cur: Any, password: str) -> None:
    """A user that can log in and read the tables, and add to the visit counts; nothing else."""
    from psycopg import sql

    exists = cur.execute("select 1 from pg_roles where rolname = 'reader'").fetchone()
    verb = sql.SQL("alter" if exists else "create")
    cur.execute(sql.SQL("{} role reader login password {}").format(verb, sql.Literal(password)))
    database = cur.execute("select current_database()").fetchone()[0]
    cur.execute(sql.SQL("grant connect on database {} to reader").format(sql.Identifier(database)))
    cur.execute("grant usage on schema public to reader")
    cur.execute("grant select on all tables in schema public to reader")
    cur.execute("grant insert, update on visits to reader")  # its one change: counting visits


def _copy(cur: Any, table: str, frame: pl.DataFrame) -> None:
    buffer = io.BytesIO()
    frame.write_csv(buffer, include_header=False, null_value="\\N")
    columns = ", ".join(frame.columns)
    with cur.copy(f"copy {table} ({columns}) from stdin (format csv, null '\\N')") as copy:
        copy.write(buffer.getvalue())


def check_loaded(folder: Path, out: Path, count: int = 300, dsn: str = "") -> None:
    """Python's estimates for a random sample of loaded homes, read back from the database.

    The C# API's tests compare their answers for the same homes with these.
    """
    import psycopg

    from .bundle import OnnxModel

    with psycopg.connect(dsn or os.environ.get("DATABASE_URL", "")) as db:
        names = [
            r[0]
            for r in db.execute(
                "select column_name from information_schema.columns "
                "where table_name = 'homes' and column_name <> 'place' order by ordinal_position"
            )
        ]
        db.execute("select setseed(0.5)")
        query = f"select {', '.join(names)} from homes order by random() limit %s"
        rows = db.execute(cast(Any, query), (count,)).fetchall()
    homes = pl.DataFrame(rows, schema=names, orient="row", infer_schema_length=None)
    low, mid, high = OnnxModel(folder).predict(homes)
    answers = {"ids": homes["id"].to_list(), "low": low, "mid": mid, "high": high}
    out.write_text(json.dumps({k: list(map(float, v)) if k != "ids" else v
                               for k, v in answers.items()}), encoding="utf-8")  # fmt: skip
