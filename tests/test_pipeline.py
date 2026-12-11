import csv
import os
import random
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from houseprices.pipeline import load, releases
from houseprices.pipeline.releases import BadFileError
from houseprices.sales import prepare

OCTOBER, NOVEMBER = date(2026, 10, 28), date(2026, 11, 27)
Row = dict[str, Any]


def official_rows(n: int = 400, start: int = 0) -> list[Row]:
    rng = random.Random(start)
    return [
        {
            "id": f"{{{i:06d}}}", "price": rng.randint(500, 900_000),
            "date": f"{date(2026, 8, 1) + timedelta(days=rng.randint(0, 60))} 00:00",
            "postcode": rng.choice(["ZZ1 1AA", "ZZ1 2AB", "Y1 1AA", ""]),
            "type": rng.choice("DSTFO"), "new": rng.choice("YN"), "tenure": rng.choice("FL"),
            "paon": rng.choice(["1", "2", "ROSE, COTTAGE", ""]), "saon": rng.choice(["", "FLAT 1"]),
            "street": rng.choice(["HIGH STREET", "QUEEN'S ROAD", ""]), "locality": "",
            "town": "TOWN", "district": "DISTRICT", "county": "COUNTY",
            "category": rng.choice("AAB"), "status": "A",
        }
        for i in range(start, start + n)
    ]  # fmt: skip


def write(path: Path, rows: list[Row], released: date = NOVEMBER) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\n")
        out.writerows(r.values() for r in rows)
    when = datetime(released.year, released.month, released.day, 12, tzinfo=UTC).timestamp()
    os.utime(path, (when, when))
    return path


@pytest.fixture
def con(tmp_path: Path) -> Any:
    # Square brackets, because DuckDB reads them as a search pattern unless told not to.
    with load.connect(tmp_path / "[7] folder" / "w.duckdb") as c:
        yield c


def folder(tmp_path: Path) -> Path:
    return tmp_path / "[7] folder"


def table(con: duckdb.DuckDBPyConnection, name: str) -> list[Any]:
    return con.execute(f"select * from {name} order by id").fetchall()


# ---- downloading


def test_a_file_is_downloaded_once(tmp_path: Path) -> None:
    source = write(tmp_path / "source.csv", official_rows())
    release = releases.latest(source.as_uri())
    assert release.released == NOVEMBER
    first = releases.download(release, tmp_path / "raw")
    stamp = first.stat().st_mtime_ns
    assert first.read_bytes() == source.read_bytes()
    assert releases.download(release, tmp_path / "raw").stat().st_mtime_ns == stamp


def test_a_file_that_changes_mid_download_is_rejected(tmp_path: Path) -> None:
    source = write(tmp_path / "source.csv", official_rows())
    release = releases.latest(source.as_uri())
    write(source, official_rows(10))
    with pytest.raises(BadFileError):
        releases.download(release, tmp_path / "raw")
    assert not list((tmp_path / "raw").glob("*.csv"))


# ---- loading


def test_loading_twice_changes_nothing(con: Any, tmp_path: Path) -> None:
    full = write(folder(tmp_path) / "full.csv", official_rows())
    changes = write(folder(tmp_path) / "changes.csv", official_rows(20, start=1000))
    load.load_full(con, full, OCTOBER, at_least=1)
    load.load_changes(con, changes, NOVEMBER, at_least=1)
    before = table(con, "raw.full_sales"), table(con, "raw.changes")
    load.load_changes(con, changes, NOVEMBER, at_least=1)
    assert (table(con, "raw.full_sales"), table(con, "raw.changes")) == before
    assert len(before[0]) == 400 and len(before[1]) == 20


def spoil(field: str, value: Any) -> Callable[[list[Row]], None]:
    return lambda rows: rows[7].update({field: value})


@pytest.mark.parametrize(
    "damage",
    [
        spoil("status", "Z"),
        spoil("price", "lots"),
        spoil("price", "-5"),
        spoil("date", "not a date"),
        spoil("date", "2031-01-01 00:00"),
        spoil("type", "X"),
        spoil("category", ""),
        spoil("id", ""),
        spoil("id", "{001001}"),
        lambda rows: [r.pop("status") for r in rows],
        lambda rows: rows.__delitem__(slice(5, None)),
    ],
    ids=["status", "price", "negative price", "date", "future date", "type", "category",
         "missing id", "repeated id", "missing column", "too few rows"],
)  # fmt: skip
def test_bad_files_leave_the_warehouse_alone(con: Any, tmp_path: Path, damage: Any) -> None:
    load.load_full(con, write(folder(tmp_path) / "f.csv", official_rows()), OCTOBER, at_least=1)
    before = table(con, "raw.full_sales")
    rows = official_rows(50, start=1000)
    damage(rows)
    with pytest.raises(BadFileError):
        load.load_changes(con, write(folder(tmp_path) / "c.csv", rows), NOVEMBER, at_least=10)
    assert table(con, "raw.full_sales") == before and table(con, "raw.changes") == []
    assert load.last_loaded(con) == OCTOBER


def test_a_missed_month_is_noticed(con: Any, tmp_path: Path) -> None:
    load.load_full(con, write(folder(tmp_path) / "f.csv", official_rows()), OCTOBER, at_least=1)
    changes = write(folder(tmp_path) / "c.csv", official_rows(20, start=1000))
    with pytest.raises(BadFileError, match="month is missing"):
        load.load_changes(con, changes, date(2026, 12, 30), at_least=1)


def test_changes_already_in_the_full_file_are_skipped(con: Any, tmp_path: Path) -> None:
    load.load_full(con, write(folder(tmp_path) / "f.csv", official_rows()), NOVEMBER, at_least=1)
    changes = write(folder(tmp_path) / "c.csv", official_rows(20, start=1000))
    assert load.load_changes(con, changes, NOVEMBER, at_least=1) == 0


# ---- the whole pipeline


class Pipeline:
    """The real Dagster job, with files on disk standing in for the website."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from houseprices.pipeline import definitions

        self.site, self.data, self.definitions = root / "site", root / "data", definitions
        monkeypatch.setattr(definitions, "DATA", self.data)
        monkeypatch.setattr(definitions, "WAREHOUSE", self.data / "w.duckdb")
        monkeypatch.setenv("HOUSEPRICES_WAREHOUSE", str(self.data / "w.duckdb"))
        monkeypatch.setattr(releases, "FULL_URL", (self.site / "full.csv").as_uri())
        monkeypatch.setattr(releases, "CHANGES_URL", (self.site / "changes.csv").as_uri())
        self.site.mkdir(parents=True)
        with zipfile.ZipFile(self.site / "codepo.zip", "w") as z:
            z.writestr("Data/CSV/zz.csv", '"ZZ1 1AA",10,1000,2000\n"ZZ1 2AB",90,0,0\n')
        monkeypatch.setattr(releases, "POSTCODES_URL", (self.site / "codepo.zip").as_uri())
        monkeypatch.setattr(load, "MIN_FULL_ROWS", 1)
        monkeypatch.setattr(load, "MIN_CHANGES", 1)

    def run(self) -> bool:
        job = self.definitions.defs.resolve_job_def("update")
        return job.execute_in_process(raise_on_error=False).success

    def sales(self) -> pl.DataFrame:
        with load.connect(self.data / "w.duckdb") as con:
            found = con.execute("select * exclude (released) from core.sales order by id")
            names = [column[0] for column in found.description or []]
            return pl.DataFrame(found.fetchall(), schema=names, orient="row")

    def published(self) -> pl.DataFrame:
        return pl.read_parquet(self.data / "sales.parquet").sort("id")


@pytest.fixture
def make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Pipeline]:
    return lambda name: Pipeline(tmp_path / name, monkeypatch)


def test_monthly_updates_match_a_full_reload(make: Callable[[str], Pipeline]) -> None:
    october = official_rows()
    added, deleted = official_rows(30, start=1000), october[:10]
    changed = [r | {"price": 123_456, "status": "C"} for r in october[10:25]]
    november = [r | {"status": "A"} for r in changed] + october[25:] + added
    gone = [r | {"status": "D"} for r in deleted]

    step = make("monthly")
    write(step.site / "full.csv", october, OCTOBER)
    write(step.site / "changes.csv", official_rows(5), OCTOBER)  # already included
    assert step.run()
    write(step.site / "changes.csv", added + changed + gone, NOVEMBER)
    assert step.run()
    monthly, published = step.sales(), step.published()
    assert step.run()  # nothing new
    assert_frame_equal(step.sales(), monthly)

    reload = make("reload")
    write(reload.site / "full.csv", november, NOVEMBER)
    write(reload.site / "changes.csv", added + changed + gone, NOVEMBER)
    assert reload.run()
    assert_frame_equal(monthly, reload.sales())
    assert_frame_equal(published, reload.published())
    assert monthly.height == 400 + 30 - 10
    # The postcode marked 90 has no known position.
    assert pl.read_parquet(step.data / "postcodes.parquet").rows() == [("ZZ11AA", 1000.0, 2000.0)]

    # The SQL and Python versions of "an ordinary home sale" must agree.
    direct = reload.data / "direct.parquet"
    prepare(reload.site / "full.csv", direct)
    blank = pl.col(pl.String).fill_null("")
    assert_frame_equal(published.with_columns(blank),
                       pl.read_parquet(direct).sort("id").with_columns(blank))  # fmt: skip


def test_a_failed_data_test_stops_publishing(make: Callable[[str], Pipeline]) -> None:
    p = make("bad")
    write(p.site / "full.csv", official_rows(), OCTOBER)
    write(p.site / "changes.csv", official_rows(5), OCTOBER)
    assert p.run()
    before = p.published()
    # Passes the file checks, but "new" should only ever be Y or N.
    bad = [r | {"new": "?", "category": "A", "type": "T", "postcode": "ZZ1 1AA", "price": 99_999}
           for r in official_rows(5, start=1000)]  # fmt: skip
    write(p.site / "changes.csv", bad, NOVEMBER)
    assert not p.run()
    assert_frame_equal(p.published(), before)
