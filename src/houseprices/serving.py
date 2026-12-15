"""Work out every home's facts as of one month and load them into PostgreSQL for the C# API.

The facts come from the same code the model was trained and tested with, so the API sees exactly
what the evaluation saw. Estimates are as of the last test month of the model's training split.
"""

import gc
import io
import json
import math
import os
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from typing import Any, cast

import polars as pl

from .evaluate import Split, add_features, pool_since
from .features import REGISTRATION_LAG, nearby_pool, price_levels
from .location import add_location
from .model import FEATURES, place_averages
from .months import month_index, month_of
from .sales import add_keys

SALE_COLUMNS = ["postcode", "type", "tenure", "paon", "saon", "street", "district", "county"]
AREAS = ["area", "outward", "sector", "kind"]
RECENT_MONTHS = 24  # sales kept for "similar sales nearby"
DERIVED = {"type_code", "freehold", "is_flat"}  # worked out by the API from the address details
SCHEMA = Path(__file__).with_name("schema.sql")
SWAP = Path(__file__).with_name("swap.sql")
ASK = Path(__file__).with_name("ask.sql")
Counties = list[str] | None
Areas = list[str] | None
BATCH_SALES = 4_200_000  # sales read per batch: about 3 GB of memory at the most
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


def in_areas(areas: list[str]) -> pl.Expr:
    """Sales whose postcode is in these postcode areas, such as DH or NE."""
    return pl.col("postcode").cast(pl.String).str.extract(r"^([A-Z]+)").is_in(areas)


def region_areas(source: Path, postcodes: pl.DataFrame, counties: list[str]) -> list[str]:
    """Postcode areas to load so every fact about homes in these counties comes out the same.

    Whole areas, because local price levels are worked out per area; every area of the counties'
    districts, for district trends; and areas near the counties, for nearby sales. Homes in
    areas left out, such as a rare mislabelled postcode, are left out too.
    """
    sales = pl.scan_parquet(source)
    inside = sales.filter(in_counties(sales, counties)).select("postcode", "district").unique()
    return sorted(_needed(_district_areas(sales), inside.collect(), postcodes))


def _district_areas(sales: pl.LazyFrame) -> pl.DataFrame:
    return sales.select("district", AREA.alias("area")).unique().collect()


def _needed(districts: pl.DataFrame, inside: pl.DataFrame, postcodes: pl.DataFrame) -> set[str]:
    """Areas of the districts these postcodes are in, and areas near them."""
    c = pl.col
    areas = set(districts.filter(c("district").is_in(inside["district"].implode()))["area"])
    keys = inside.select(c("postcode").str.replace_all(" ", "").alias("postcode_key"))
    placed = keys.join(postcodes, on="postcode_key")
    box = pl.lit(True)
    for axis in ("east", "north"):
        # The middle 99.8%: a few mislabelled postcodes would stretch the box across England.
        low, high = (float(placed[axis].quantile(q) or 0) for q in (0.001, 0.999))
        box = box & c(axis).is_between(low - EDGE_METRES, high + EDGE_METRES)
    near = postcodes.filter(box).select(c("postcode_key").str.extract(r"^([A-Z]+)"))
    return (areas | set(near["postcode_key"])) - {None}


def area_districts(source: Path) -> tuple[dict[str, set[str]], dict[str, int]]:
    """The districts each postcode area's sales are in, and how many sales each district has."""
    sales = pl.scan_parquet(source).filter(AREA.is_not_null())
    pairs = _district_areas(sales).drop_nulls()
    sizes = sales.group_by("district").len().drop_nulls().collect()
    return (
        {str(a): set(g["district"]) for (a,), g in pairs.group_by("area")},
        dict(sizes.iter_rows()),
    )


def read_areas(source: Path, postcodes: pl.DataFrame, areas: list[str]) -> pl.DataFrame:
    """Sales in these postcode areas, and every sale in the districts they're in.

    With levels and a pool from `national_levels` and `national_pool`, that is everything the
    facts about these areas' homes depend on.
    """
    sales = pl.scan_parquet(source)
    districts = sales.filter(AREA.is_in(areas)).select("district").unique().collect()
    wanted = AREA.is_in(areas) | pl.col("district").is_in(districts["district"].implode())
    return slim(add_location(add_keys(sales.filter(wanted).collect()), postcodes))


def national_levels(source: Path) -> pl.DataFrame:
    """`price_levels` from every sale in the country."""
    c = pl.col
    sales = pl.scan_parquet(source).select(
        AREA.alias("area"), "type",
        (month_of(c("date")) // 3).alias("quarter"), c("price").cast(pl.Float64).log().alias("y"),
    )  # fmt: skip
    levels = cast(pl.LazyFrame, price_levels(cast(Any, sales))).collect()
    return levels.with_columns(c("area", "type").cast(pl.Categorical))  # as `slim` stores them


def national_pool(
    source: Path, postcodes: pl.DataFrame, split: Split, levels: pl.DataFrame
) -> pl.DataFrame:
    """`nearby_pool` from every sale in the country, worked out one postcode area at a time."""
    areas = pl.scan_parquet(source).select(AREA).unique().drop_nulls().collect()["postcode"]
    parts = []
    for area in sorted(areas):
        sales = read_region(source, postcodes, [area])
        if sales.filter(pl.col("month") >= pool_since(split)).height:  # some areas have none
            parts.append(nearby_pool(sales, pool_since(split), levels))
        del sales
    return pl.concat(parts)


def area_batches(
    needs: dict[str, set[str]],
    sizes: dict[str, int],
    centres: dict[str, tuple[float, float]],
    most: int = BATCH_SALES,
) -> list[list[str]]:
    """Group neighbouring postcode areas so each group reads at most `most` sales.

    Each group is the areas whose homes are worked out together. Starting from the north, a
    group takes the nearest areas that still fit. An area too big on its own is a group alone.
    """  # fmt: skip
    left = sorted(needs, key=lambda a: (-centres.get(a, (0, 0))[1], a))
    batches = []
    while left:
        seed = left[0]
        group, reading = [seed], set(needs[seed])
        here = centres.get(seed, (0, 0))
        for area in sorted(left[1:], key=lambda a: math.dist(here, centres.get(a, here))):
            wider = reading | needs[area]
            if sum(sizes.get(a, 0) for a in wider) <= most:
                group.append(area)
                reading = wider
        batches.append(sorted(group))
        left = [a for a in left if a not in group]
    return batches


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
    areas: Areas = None,
    levels: pl.DataFrame | None = None,
    pool: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One row per known home, with its facts as of the split's last test month.

    Only homes that had sold by then are included, so later sales can't reveal that a home exists.
    `levels` and `pool` from `national_levels` and `national_pool` let `sales` be just the homes'
    own areas and districts (see `read_areas`).
    """
    month, day = as_of(split)
    c = pl.col
    known = sales.filter(c("home").is_not_null() & (c("month") <= month))
    latest = known.sort("date", "id").group_by("home", maintain_order=True).last()
    if counties:
        latest = latest.filter(in_counties(sales, counties))
    if areas:
        latest = latest.filter(in_areas(areas))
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
    homes = add_features(homes, sales, split, levels, pool)
    first, last = month_index(split.learn_from), month_index(split.adjust_from) - 1
    learn = sales.filter((c("new") == "N") & c("month").is_between(first, last))
    return place_averages(learn, homes, national)


def recent_sales(
    sales: pl.DataFrame, split: Split, counties: Counties = None, areas: Areas = None
) -> pl.DataFrame:
    """Sales registered by the estimate date, for showing similar homes nearby."""
    known_to = as_of(split)[0] - REGISTRATION_LAG
    c = pl.col
    recent = sales.filter(c("month").is_between(known_to - RECENT_MONTHS + 1, known_to))
    if counties:
        recent = recent.filter(in_counties(sales, counties))
    if areas:
        recent = recent.filter(in_areas(areas))
    return recent.select("id", "price", "date", *SALE_COLUMNS, "new", "east", "north")


def numeric_facts() -> list[str]:
    return [f for f in FEATURES if f not in DERIVED]


def schema() -> str:
    # The model works in 32-bit numbers, so 64-bit storage would only take twice the space.
    columns = ",\n    ".join(f"{f} real" for f in numeric_facts())
    return SCHEMA.read_text(encoding="utf-8").replace("{FACTS}", columns)


def _connect(dsn: str) -> Any:
    import psycopg

    # The schema is built at run time, which psycopg's types reject: hence Any.
    return psycopg.connect(dsn or os.environ.get("DATABASE_URL", ""), autocommit=False)


def load(homes: pl.DataFrame, recent: pl.DataFrame, about: dict[str, Any], dsn: str = "") -> None:
    """Replace the database's homes and recent sales.

    With no `dsn`, uses DATABASE_URL or the PG* environment settings. With READER_PASSWORD set,
    also makes (or updates) the read-only `reader` user the site connects as.
    """
    load_batches([lambda: (homes, recent)], about, dsn)


Batch = Callable[[], tuple[pl.DataFrame, pl.DataFrame]]


def load_batches(
    batches: Iterable[Batch], about: dict[str, Any], dsn: str = "", swap: bool = True
) -> None:
    """Load batches of homes and recent sales into new tables, then put them in use at once.

    The site keeps using the old tables until the end. Each batch is committed on its own; if
    the load stops, running it again with the same plan carries on after the last batch done.
    With `swap` False the new tables are left ready for `swap_in`, to copy them elsewhere first.
    """
    plan = json.dumps(about, default=str, sort_keys=True)
    with _connect(dsn) as db:
        cur = db.cursor()
        resuming = cur.execute(
            "select value from about_next where key = '_plan'"
            if _exists(cur, "about_next") else "select null where false"
        ).fetchone() == (plan,)  # fmt: skip
        if not resuming:
            cur.execute(schema())
            cur.execute("insert into about_next values ('_plan', %s)", (plan,))
        db.commit()
        done = {r[0] for r in cur.execute("select number from load_done")}
        for number, make in enumerate(batches):
            if number in done:
                continue
            homes, recent = make()
            _copy(cur, "homes_next", _home_rows(homes))
            _copy(cur, "recent_sales_next", recent)
            cur.execute("insert into load_done values (%s)", (number,))
            db.commit()
            print(
                f"  batch {number + 1}: {homes.height:,} homes, {recent.height:,} sales", flush=True
            )
            del homes, recent
            gc.collect()
        cur.execute("delete from about_next")
        cur.executemany(
            "insert into about_next (key, value) values (%s, %s)",
            [(k, json.dumps(v, default=str)) for k, v in about.items()],
        )
        db.commit()
        _prepare(db)
        if swap:
            swap_in(dsn)


def _home_rows(homes: pl.DataFrame) -> pl.DataFrame:
    return homes.select(
        "home", *SALE_COLUMNS, "outward", "sector", "last_date",  # east, north: facts
        *[pl.col(f).cast(pl.Float32) for f in numeric_facts()],
    )  # fmt: skip


def _exists(cur: Any, table: str) -> bool:
    return cur.execute("select to_regclass(%s) is not null", (table,)).fetchone()[0]


def _prepare(db: Any) -> None:
    """Positions, search indexes and statistics for the new tables, done once at the end."""
    cur = db.cursor()
    for table in ("homes_next", "recent_sales_next"):
        cur.execute(
            f"update {table} set place = ST_SetSRID(ST_MakePoint(east, north), 27700) "
            "where east is not null and place is null"
        )
    db.commit()
    cur.execute("""
        create index if not exists homes_next_postcode on homes_next (replace(postcode, ' ', ''));
        create index if not exists recent_sales_next_place on recent_sales_next using gist (place);
        create index if not exists recent_sales_next_type on recent_sales_next (type, date);
        drop table if exists load_done;
        """)  # fmt: skip
    db.commit()
    db.autocommit = True  # vacuum can't run in a transaction
    cur.execute("vacuum analyze homes_next")
    cur.execute("vacuum analyze recent_sales_next")
    db.autocommit = False


def swap_in(dsn: str = "") -> None:
    """Put the new tables in use in one step, replacing the old ones.

    With READER_PASSWORD set, also makes (or updates) the read-only `reader` user.
    """
    with _connect(dsn) as db:
        cur = db.cursor()
        cur.execute(SWAP.read_text(encoding="utf-8"))
        if password := os.environ.get("READER_PASSWORD"):
            grant_reader(cur, password)
        elif cur.execute("select 1 from pg_roles where rolname = 'reader'").fetchone():
            cur.execute("grant select on homes, recent_sales, about, streets to reader")
        prepare_asking(cur)


def prepare_asking(cur: Any) -> None:
    """What "Ask the data" reads, and the `asker` login that reads it (with ASKER_PASSWORD set).

    The login sees only the `ask` schema, can't change anything, and gives up on a query after
    a few seconds.
    """
    from psycopg import sql

    if password := os.environ.get("ASKER_PASSWORD"):
        exists = cur.execute("select 1 from pg_roles where rolname = 'asker'").fetchone()
        verb = sql.SQL("alter" if exists else "create")
        cur.execute(
            sql.SQL("{} role asker login connection limit 4 password {}").format(
                verb, sql.Literal(password)
            )
        )
        database = cur.execute("select current_database()").fetchone()[0]
        cur.execute(
            sql.SQL("grant connect on database {} to asker").format(sql.Identifier(database))
        )
        cur.execute("alter role asker set default_transaction_read_only = on")
        cur.execute("alter role asker set statement_timeout = '8s'")
        cur.execute("alter role asker set search_path = ask")
    cur.execute(ASK.read_text(encoding="utf-8"))


def ask_setup(dsn: str = "") -> None:
    """Build what "Ask the data" reads without loading anything."""
    with _connect(dsn) as db:
        prepare_asking(db.cursor())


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
