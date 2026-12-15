"""The graders of the AI tests: they must read figures and names as people write them."""

import pytest

from houseprices.ai_eval import has_name, has_number, numbers


def test_numbers_are_read_as_written() -> None:
    text = "The median was £245,800 (from 1,174 sales), about £1.2m in Chelsea, 52% flats, £450k."
    assert numbers(text) == [245_800, 1_174, 1_200_000, 52, 450_000]


@pytest.mark.parametrize(
    ("text", "expected", "passes"),
    [
        ("It was £248,000.", 248_000, True),
        ("It was about £250,000.", 248_000, True),  # within 1%
        ("It was £260,000.", 248_000, False),
        ("51.9% were flats", 51.95, True),
        ("about 2.02 million pounds", 2_015_911.6, True),
    ],
)
def test_a_figure_counts_if_close_enough(text: str, expected: float, passes: bool) -> None:
    assert has_number(text, expected, rel=0.01) is passes


def test_places_are_found_however_they_are_written() -> None:
    answer = "Kensington & Chelsea, then Westminster, then Camden."
    assert has_name(answer, "KENSINGTON AND CHELSEA")
    assert has_name(answer, "CITY OF WESTMINSTER")
    assert has_name(answer, "CAMDEN")
    assert not has_name(answer, "BARNET")
    assert not has_name("DH12 is dear", "DH1")
