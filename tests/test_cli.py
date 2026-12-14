"""Each database command does its own job and then stops."""

import sys

import pytest

from houseprices import cli, serving


def test_swap_in_stops_after_swapping(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(serving, "swap_in", lambda: calls.append("swap"))
    monkeypatch.setattr(sys, "argv", ["houseprices", "swap-in"])
    cli.main()  # going on would read sales files that weren't given, and fail
    assert calls == ["swap"]


def test_load_country_stops_after_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(cli, "load_country", lambda *args: calls.append(args))
    monkeypatch.setattr(sys, "argv", ["houseprices", "load-country", "sales", "postcodes"])
    # Going on would read every sale in the country into memory (here: a file that isn't there).
    cli.main()
    assert len(calls) == 1
