"""Months and quarters as whole numbers, so they can be compared and subtracted."""

import polars as pl


def month_index(year_month: str) -> int:
    """'2026-04' -> a number that goes up by one each month."""
    year, month = year_month.split("-")
    if len(year) != 4 or not 1 <= int(month) <= 12:
        raise ValueError(f"expected YYYY-MM, got {year_month!r}")
    return int(year) * 12 + int(month) - 1


def month_of(date: pl.Expr) -> pl.Expr:
    return date.dt.year().cast(pl.Int32) * 12 + date.dt.month().cast(pl.Int32) - 1


def last_full_quarter(month: pl.Expr) -> pl.Expr:
    """The latest quarter that has completely finished by the end of this month."""
    return (month + 1) // 3 - 1
