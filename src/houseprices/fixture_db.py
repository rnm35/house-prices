"""A small copy of the site's database for the API's tests: the homes and recent sales of a few
postcode sectors, taken from a loaded database and built with the load's own schema.sql and
swap.sql, then written out as SQL. The API's tests load it into a throwaway PostgreSQL, so the
real queries are tested on CI, where the full database isn't available."""

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .serving import SWAP, _prepare, schema

SECTORS = ["DL14 0", "SE15 3"]  # a County Durham village and a part of London with many flats
# The home page's example postcodes in these sectors, which the browser tests click.
EXAMPLES = ["DL14 0JA", "SE15 3AX"]


def _dsn(database: str) -> str:
    return (
        " ".join(
            f"{k}={os.environ[v]}"
            for k, v in (("host", "PGHOST"), ("port", "PGPORT"), ("user", "PGUSER"))
            if v in os.environ
        )
        + f" dbname={database}"
    )


def build(
    out: Path,
    sectors: list[str],
    pg_bin: Path,
    postcodes: int = 12,
    name: str = "houseprices_fixture",
) -> dict:
    """Homes in the first `postcodes` postcodes of each sector, and every recent sale in them."""
    import psycopg

    source = os.environ["PGDATABASE"]
    prefixes = [s.replace(" ", "") for s in sectors]
    with psycopg.connect(_dsn(source)) as db:
        columns = [
            r[0]
            for r in db.execute(
                "select column_name from information_schema.columns where table_name = 'homes'"
                " and column_name not in ('id', 'place') order by ordinal_position"
            )
        ]
        match = " or ".join("replace(postcode, ' ', '') like %s" for _ in prefixes)
        args = [p + "%" for p in prefixes]
        homes = db.execute(
            f"select {', '.join(columns)} from homes where {match} order by id",  # type: ignore[arg-type]
            args,
        ).fetchall()
        where = columns.index("postcode")
        kept = set(EXAMPLES) | {
            code
            for sector in sectors
            for code in sorted({h[where] for h in homes if h[where][:-2] == sector})[:postcodes]
        }
        homes = [h for h in homes if h[where] in kept]
        sale_columns = [
            r[0]
            for r in db.execute(
                "select column_name from information_schema.columns"
                " where table_name = 'recent_sales' and column_name <> 'place'"
                " order by ordinal_position"
            )
        ]
        sales = db.execute(
            f"select {', '.join(sale_columns)} from recent_sales where {match}",  # type: ignore[arg-type]
            args,
        ).fetchall()
        about = db.execute("select key, value from about").fetchall()

    with psycopg.connect(_dsn(source), autocommit=True) as admin:
        admin.execute(f"drop database if exists {name}")  # type: ignore[arg-type]
        admin.execute(f"create database {name}")  # type: ignore[arg-type]
    try:
        with psycopg.connect(_dsn(name)) as db:
            cur: Any = db.cursor()
            cur.execute(schema())
            cur.executemany(
                f"insert into homes_next ({', '.join(columns)}) values"
                f" ({', '.join(['%s'] * len(columns))})",
                homes,
            )
            cur.executemany(
                f"insert into recent_sales_next ({', '.join(sale_columns)}) values"
                f" ({', '.join(['%s'] * len(sale_columns))})",
                sales,
            )
            cur.executemany("insert into about_next (key, value) values (%s, %s)", about)
            db.commit()
            _prepare(db)
            cur.execute(SWAP.read_text(encoding="utf-8"))
            db.commit()
        dump = subprocess.run(
            [
                str(pg_bin / "pg_dump"),
                *(["-h", os.environ["PGHOST"]] if "PGHOST" in os.environ else []),
                *(["-p", os.environ["PGPORT"]] if "PGPORT" in os.environ else []),
                *(["-U", os.environ["PGUSER"]] if "PGUSER" in os.environ else []),
                "--no-owner",
                "--no-privileges",
                "--inserts",
                "--exclude-table-data=visits",
                name,
            ],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        ).stdout
    finally:
        with psycopg.connect(_dsn(source), autocommit=True) as admin:
            admin.execute(f"drop database if exists {name}")  # type: ignore[arg-type]
    # Lines for psql alone (\restrict in newer versions) and comments are left out, so the file
    # runs as one batch of plain SQL.
    lines = [line for line in dump.splitlines() if not line.startswith(("\\", "--"))]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    out.write_text(
        f"-- The homes and recent sales of postcode sectors {', '.join(sectors)}, made by\n"
        "-- `houseprices fixture-db` from a loaded database. Land Registry data © Crown copyright\n"
        "-- and database right; OS and Royal Mail data © their owners (see the README).\n"
        + text
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return {"homes": len(homes), "sales": len(sales), "bytes": out.stat().st_size}
