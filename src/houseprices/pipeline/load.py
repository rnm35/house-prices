"""Check files and load them into the warehouse.

Loading the same file twice changes nothing, and a bad file leaves the warehouse as it was.
"""

import glob
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import duckdb

from ..sales import RAW_COLUMNS
from .releases import BadFileError

MIN_FULL_ROWS = 25_000_000
MIN_CHANGES = 10_000
MAX_CHANGES = 1_000_000
MAX_GAP_DAYS = 45  # each monthly file holds one month, so missing one means starting again


@contextmanager
def connect(warehouse: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    warehouse.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(warehouse))
    try:
        # Keep most work on disk, so 30 million rows don't need 30 million rows of memory.
        con.execute("set preserve_insertion_order = false")
        con.execute("create schema if not exists raw")
        con.execute(
            "create table if not exists raw.loads "
            "(kind varchar, released date, row_count bigint, primary key (kind, released))"
        )
        columns = ", ".join(f"{c} varchar" for c in RAW_COLUMNS)
        con.execute(f"create table if not exists raw.full_sales ({columns}, released date)")
        con.execute(f"create table if not exists raw.changes ({columns}, released date)")
        yield con
    finally:
        con.close()


def last_loaded(con: duckdb.DuckDBPyConnection, kind: str | None = None) -> date | None:
    row = con.execute(
        "select max(released) from raw.loads where kind = coalesce(?, kind)", [kind]
    ).fetchone()
    return row[0] if row else None


def _read(con: duckdb.DuckDBPyConnection, path: Path, released: date) -> None:
    columns = "{" + ", ".join(f"'{c}': 'varchar'" for c in RAW_COLUMNS) + "}"
    # glob.escape: folder names may contain [ ], which DuckDB would read as a search pattern.
    name = glob.escape(path.as_posix()).replace("'", "''")
    try:
        con.execute(
            f"create or replace temp table incoming as select *, date '{released}' as released "
            f"from read_csv('{name}', header = false, columns = {columns}, "
            "delim = ',', quote = '\"', escape = '\"')"
        )
    except duckdb.Error as e:
        raise BadFileError(f"{path.name} isn't in the expected format: {e}") from e


def _check(con: duckdb.DuckDBPyConnection, statuses: str, at_least: int, at_most: int) -> int:
    row = con.execute(
        f"""
        select count(*),
               count(*) - count(distinct id),
               count(*) filter (id is null or id = ''),
               count(*) filter (status is null or status not in ({statuses})),
               count(*) filter (coalesce(try_cast(price as bigint), 0) < 1),
               count(*) filter (try_cast(date as timestamp) is null
                                or try_cast(date as timestamp) < timestamp '1995-01-01'
                                or try_cast(date as timestamp) > released),
               count(*) filter (type is null or type not in ('D', 'S', 'T', 'F', 'O')),
               count(*) filter (category is null or category not in ('A', 'B'))
        from incoming
        """
    ).fetchone()
    assert row is not None
    rows, *problems = row
    if not at_least <= rows <= at_most:
        raise BadFileError(f"{rows:,} rows; expected {at_least:,} to {at_most:,}")
    names = [
        "repeated ids",
        "missing ids",
        "statuses",
        "prices",
        "dates",
        "home types",
        "categories",
    ]
    found = [f"{n:,} bad {name}" for n, name in zip(problems, names, strict=True) if n]
    if found:
        raise BadFileError("; ".join(found))
    return rows


def _save(con: duckdb.DuckDBPyConnection, steps: list[str], kind: str, on: date, n: int) -> None:
    con.begin()
    try:
        for step in steps:
            con.execute(step)
        con.execute("insert or replace into raw.loads values (?, ?, ?)", [kind, on, n])
        con.commit()
    except BaseException:
        con.rollback()
        raise


def load_full(
    con: duckdb.DuckDBPyConnection, path: Path, released: date, at_least: int | None = None
) -> int:
    """Replace everything with a complete file."""
    _read(con, path, released)
    rows = _check(con, "'A'", MIN_FULL_ROWS if at_least is None else at_least, 100_000_000)
    _save(
        con,
        [
            "delete from raw.full_sales",
            "delete from raw.changes",
            "delete from raw.loads",
            "insert into raw.full_sales select * from incoming",
        ],
        "full", released, rows,
    )  # fmt: skip
    con.execute("drop table incoming")
    return rows


def load_changes(
    con: duckdb.DuckDBPyConnection, path: Path, released: date, at_least: int | None = None
) -> int:
    """Add one monthly file of additions, changes and deletions. Returns 0 if already included."""
    base, newest = last_loaded(con, "full"), last_loaded(con)
    if base is None or newest is None:
        raise BadFileError("load the complete file first")
    if released <= base:
        return 0  # the complete file already includes these
    if released < newest:
        raise BadFileError(f"{released} is older than the newest file loaded, {newest}")
    if (gap := (released - newest).days) > MAX_GAP_DAYS:
        raise BadFileError(f"{gap} days since the last file, so a month is missing: reload in full")
    _read(con, path, released)
    rows = _check(con, "'A', 'C', 'D'", MIN_CHANGES if at_least is None else at_least, MAX_CHANGES)
    _save(
        con,
        [
            f"delete from raw.changes where released = date '{released}'",
            "insert into raw.changes select * from incoming",
        ],
        "changes", released, rows,
    )  # fmt: skip
    con.execute("drop table incoming")
    return rows


def publish(con: duckdb.DuckDBPyConnection, target: Path) -> int:
    """Write the checked sales for the model to use, replacing the old file in one step."""
    part = target.with_suffix(".part")
    name = part.as_posix().replace("'", "''")
    con.execute(
        "copy (select id, price, date, postcode, type, new, tenure, paon, saon, street, "
        f"district, county from core.home_sales) to '{name}' (format parquet, compression zstd)"
    )
    part.replace(target)
    row = con.execute("select count(*) from core.home_sales").fetchone()
    assert row is not None
    return row[0]
