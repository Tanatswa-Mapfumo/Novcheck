"""ADR-151: patent numbers as offices write them."""

import pytest

from novelty_harness.evidence.normalization.identifiers import (
    normalize_patent_number,
    same_patent,
)


@pytest.mark.parametrize(
    "number",
    ["EP1000000A1", "US2016900002A1", "JPH09123456A", "JPS6012345U", "TWM345678U",
     "USRE12345E", "USD123456S", "IN123DE2010A", "US1234A", "EP1A1", "WO2015123456A1"],
)  # fmt: skip
def test_office_forms_are_read(number: str) -> None:
    assert normalize_patent_number(number) == number


@pytest.mark.parametrize("text", ["", "US", "relay", "12345", "10.5555/x1", "ABCDE123",
     "PMC1234567", "ISBN12345", "ISSN12345678", "ITEM12345", "AB1C", "IN5AB"])  # fmt: skip
def test_other_text_is_not(text: str) -> None:
    assert normalize_patent_number(text) is None


@pytest.mark.parametrize(
    ("one", "two"),
    [("EP1234567", "EP1234567A1"), ("EP1234567A1", "EP1234567B1"), ("JPH09123456", "JP09123456A"),
     ("JPS6012345A", "JPS60012345"), ("JPS60123456A", "JP60123456A"),
     ("US2016900002A1", "US20160900002A1"), ("USD123456S", "USD123456")],
)  # fmt: skip
def test_one_patent_in_two_forms(one: str, two: str) -> None:
    assert same_patent(one, two) and same_patent(two, one)


@pytest.mark.parametrize(
    ("one", "two"),
    [("EP1234567A1", "US1234567A1"), ("EP1234567", "EP1234568"), ("KR1234567B1", "KR1234567Y1"),
     ("JP3123456U", "JP3123456B2"), ("JPH09123456A", "JPH09123456B2"), ("USD123456S", "US123456A"),
     ("JPS5123456B2", "JP5123456B2"), ("JPS09123456A", "JPH09123456A")],
)  # fmt: skip
def test_two_patents_with_like_numbers(one: str, two: str) -> None:
    assert not same_patent(one, two) and not same_patent(two, one)
