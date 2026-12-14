"""Loading one region must give the same facts about its homes as using every sale."""

import os
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from conftest import add_locations, made_up_sales

from houseprices import serving
from houseprices.evaluate import DEVELOPMENT
from houseprices.features import NEARBY
from houseprices.model import FEATURES
from houseprices.sales import add_keys

SPLIT = DEVELOPMENT["Jul-Aug 2026"]
NORTH = ["NORTH"]


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, pl.DataFrame]:
    """Towns 1-2 are in area ZZ and county NORTH; towns 3-4 in area YY and county SOUTH."""
    raw = made_up_sales().with_columns(
        pl.col("postcode").str.replace(r"^ZZ([34])", "YY$1"),
        pl.when(pl.col("postcode").str.contains(r"^ZZ[12]"))
        .then(pl.lit("NORTH"))
        .otherwise(pl.lit("SOUTH"))
        .alias("county"),
    )
    # The north used another name until 2019, as County Durham did until 2009. Some homes haven't
    # sold since, so their latest sale still uses it.
    old = pl.col("date") < pl.date(2019, 1, 1)
    raw = raw.filter(old | (pl.col("paon").cast(pl.Int32) % 7 != 0)).with_columns(
        pl.when(old & (pl.col("county") == "NORTH"))
        .then(pl.lit("OLD NORTH"))
        .otherwise(pl.col("county"))
        .alias("county")
    )
    source = tmp_path_factory.mktemp("sales") / "sales.parquet"
    raw.write_parquet(source)
    placed = add_locations(raw.select("postcode").unique())
    postcodes = placed.select(
        pl.col("postcode").str.replace_all(" ", "").alias("postcode_key"), "east", "north"
    )
    return source, postcodes


def facts(homes: pl.DataFrame) -> pl.DataFrame:
    return homes.sort("home").select("home", *[f for f in FEATURES if f in homes.columns])


def test_homes_are_found_whatever_name_their_last_sale_used(
    files: tuple[Path, pl.DataFrame],
) -> None:
    source, postcodes = files
    sales = serving.slim(serving.add_location(add_keys(pl.read_parquet(source)), postcodes))
    north = sales.filter(pl.col("postcode").cast(pl.String).str.starts_with("ZZ"))
    expected = north.filter(pl.col("month") <= serving.as_of(SPLIT)[0])["home"].n_unique()
    assert serving.homes_as_of(sales, SPLIT, NORTH).height == expected


def test_the_right_areas_are_chosen(files: tuple[Path, pl.DataFrame], monkeypatch) -> None:
    source, postcodes = files
    # Town 3 is 10 km from town 2, so area YY is needed for sales just across the boundary.
    assert serving.region_areas(source, postcodes, NORTH) == ["YY", "ZZ"]
    monkeypatch.setattr(serving, "EDGE_METRES", 0)
    assert serving.region_areas(source, postcodes, NORTH) == ["ZZ"]


def test_a_region_gives_the_same_facts_as_everything(
    files: tuple[Path, pl.DataFrame], monkeypatch
) -> None:
    source, postcodes = files
    full = serving.slim(serving.add_location(add_keys(pl.read_parquet(source)), postcodes))
    expected = facts(serving.homes_as_of(full, SPLIT, NORTH))
    national = serving.national_learn(source, SPLIT)

    # Areas chosen as in real use: every fact matches.
    region = serving.read_region(source, postcodes, serving.region_areas(source, postcodes, NORTH))
    assert_same(facts(serving.homes_as_of(region, SPLIT, NORTH, national)), expected, FEATURES)

    # Without the neighbouring area, only nearby-sales facts may change; the rest still match.
    small = serving.read_region(source, postcodes, ["ZZ"])
    got = facts(serving.homes_as_of(small, SPLIT, NORTH, national))
    assert_same(got, expected, [f for f in FEATURES if f not in NEARBY])
    # And without the national averages, the first level of place averages is wrong.
    wrong = facts(serving.homes_as_of(small, SPLIT, NORTH))
    assert not np.allclose(wrong["kind_y"].to_numpy(), expected["kind_y"].to_numpy())


def assert_same(got: pl.DataFrame, expected: pl.DataFrame, columns: list[str]) -> None:
    assert got["home"].to_list() == expected["home"].to_list()
    assert got.height > 100
    for name in columns:
        if name not in expected.columns:
            continue
        a, b = got[name].cast(pl.Float64).to_numpy(), expected[name].cast(pl.Float64).to_numpy()
        assert np.allclose(a, b, equal_nan=True), name


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="needs a throwaway PostgreSQL database with PostGIS: set TEST_DATABASE_URL",
)
def test_the_site_reads_as_a_user_that_cannot_change_anything(
    files: tuple[Path, pl.DataFrame], monkeypatch
) -> None:
    import psycopg
    from psycopg.conninfo import make_conninfo

    source, postcodes = files
    region = serving.read_region(source, postcodes, ["ZZ"])
    homes = serving.homes_as_of(region, SPLIT, NORTH, serving.national_learn(source, SPLIT))
    recent = serving.recent_sales(region, SPLIT, NORTH)
    monkeypatch.setenv("READER_PASSWORD", "made-up-for-this-test")
    url = os.environ["TEST_DATABASE_URL"]
    serving.load(homes, recent, {"as_of": "2026-08-15"}, url)
    with psycopg.connect(url) as db:
        db.execute("insert into visits values (current_date, 'page', 7)")
    serving.load(homes, recent, {"as_of": "2026-08-15"}, url)  # again: the user already exists

    reader = make_conninfo(url, user="reader", password="made-up-for-this-test")
    with psycopg.connect(reader) as db:
        assert db.execute("select count(*) from homes").fetchone() == (homes.height,)
        # Visit counts survive a reload, and the site may add to them...
        assert db.execute("select count from visits").fetchone() == (7,)
        db.execute("update visits set count = count + 1")
        # ...but change nothing else.
        for change in ("delete from homes", "delete from visits", "drop table about"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(change)
            db.rollback()
