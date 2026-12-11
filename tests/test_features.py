from datetime import date

import polars as pl

from houseprices.features import add_history
from houseprices.months import last_full_quarter, month_index
from houseprices.sales import add_keys, ordinary_sales, read_raw


def sale(id: str, price: int, day: date, paon: str = "1", **other: str) -> dict[str, object]:
    row: dict[str, object] = {
        "id": id, "price": price, "date": day, "postcode": "ZZ1 1AA", "type": "T", "new": "N",
        "tenure": "F", "paon": paon, "saon": "", "street": "HIGH STREET", "district": "D",
        "county": "C",
    }  # fmt: skip
    return row | other


def market(day: date, price: int, n: int = 6) -> list[dict[str, object]]:
    """Enough ordinary sales to set the local price level."""
    return [sale(f"m{day}{i}", price, day, paon=f"m{day}{i}") for i in range(n)]


def history_for(*rows: dict[str, object]) -> dict[str, object]:
    sales = add_keys(pl.DataFrame([*market(date(2020, 2, 1), 100_000),
                                   *market(date(2026, 2, 1), 150_000), *rows]))  # fmt: skip
    target = sales.filter((pl.col("home") == sales.filter(pl.col("id") == "now")["home"][0])
                          & (pl.col("id") == "now"))  # fmt: skip
    return add_history(target, sales, trained_to=month_index("2026-04")).row(0, named=True)


NOW = sale("now", 180_000, date(2026, 7, 10))


def test_an_old_price_is_brought_up_to_date() -> None:
    h = history_for(sale("old", 120_000, date(2020, 2, 5)), NOW)
    # It sold for 20% over the local price, which has since risen to 150,000.
    assert round(pl.Series([h["updated_last"]]).exp()[0] / 180_000, 2) == 1.0
    assert h["earlier_sales"] == 1


def test_a_home_never_sold_before_has_no_history() -> None:
    h = history_for(NOW)
    assert h["last_y"] is None and h["earlier_sales"] == 0


def test_a_sale_recorded_twice_is_not_its_own_history() -> None:
    assert history_for(sale("copy", 180_000, date(2026, 7, 10)), NOW)["earlier_sales"] == 0


def test_a_recent_sale_not_yet_registered_is_ignored() -> None:
    assert history_for(sale("recent", 170_000, date(2026, 5, 20)), NOW)["earlier_sales"] == 0


def test_homes_without_a_number_are_not_matched_to_each_other() -> None:
    rows = [sale("a", 100_000, date(2020, 2, 5), paon=""), sale("b", 900_000, date(2021, 1, 1))]
    sales = add_keys(pl.DataFrame(rows))
    assert sales.filter(pl.col("id") == "a")["home"][0] is None


def test_last_full_quarter() -> None:
    months = pl.DataFrame({"m": [month_index(f"2026-{m:02d}") for m in (2, 3, 4, 5, 6)]})
    q = months.select(last_full_quarter(pl.col("m")))["m"].to_list()
    first = month_index("2026-01") // 3
    assert q == [first - 1, first, first, first, first + 1]


def test_reading_the_official_file(tmp_path) -> None:
    row = (
        '"{i}","{p}","2026-01-05 00:00","{pc}","{t}","N","F","1","",'
        '"HIGH ST","","TOWN","D","C","{c}","A"'
    )
    lines = [
        row.format(i="{1}", p=100000, pc="ZZ1 1AA", t="T", c="A"),
        row.format(i="{2}", p=100000, pc="ZZ1 1AA", t="T", c="B"),  # not a standard sale
        row.format(i="{3}", p=100000, pc="ZZ1 1AA", t="O", c="A"),  # not a home
        row.format(i="{4}", p=100000, pc="", t="T", c="A"),  # no postcode
        row.format(i="{5}", p=1, pc="ZZ1 1AA", t="T", c="A"),  # not a real price
    ]
    f = tmp_path / "pp.csv"
    f.write_text("\n".join(lines) + "\n")
    kept = ordinary_sales(read_raw(f)).collect()
    assert kept["id"].to_list() == ["{1}"] and kept["date"][0] == date(2026, 1, 5)
