from datetime import date

import polars as pl

from houseprices.district_map import FEWEST, districts


def test_sectors_take_the_last_year_and_need_enough_sales():
    sales = pl.DataFrame(
        {
            "date": [date(2026, 10, 30)] * FEWEST
            + [date(2026, 1, 1)] * FEWEST
            + [date(2024, 1, 1)] * 50,
            "postcode": ["DH5 9ES"] * FEWEST
            + ["TS1 1AA"] * (FEWEST - 1)
            + ["TS1 1AB"]
            + ["DH5 9ES"] * 50,
            "price": [100_000] * (FEWEST - 1) + [300_000] + [50_000] * FEWEST + [999_999] * 50,
        }
    )
    postcodes = pl.DataFrame(
        {
            "postcode_key": ["DH59ES", "DH59ET", "TS11AA"],
            "east": [430_000.0, 430_200.0, 449_000.0],
            "north": [548_000.0, 548_400.0, 520_000.0],
        }
    )
    found, period = districts(sales, postcodes)
    assert period == {"from": "2025-10-31", "to": "2026-10-30"}
    rows = {r["district"]: r for r in found.to_dicts()}
    assert rows["DH5 9"]["median"] == 100_000  # sales from 2024 left out
    assert rows["DH5 9"]["sales"] == FEWEST
    assert rows["DH5 9"]["east"] == 430_100.0  # the middle of its postcodes
    assert rows["TS1 1"]["sales"] == FEWEST
