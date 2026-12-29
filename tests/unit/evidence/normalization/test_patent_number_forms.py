"""ADR-151: patent numbers as offices write them."""

import pytest

from novelty_harness.evidence.normalization.identifiers import normalize_patent_number


@pytest.mark.parametrize(
    "number",
    ["EP1000000A1", "US2016900002A1", "JPH09123456A", "JPS6012345U", "TWM345678U",
     "USRE12345E", "USD123456S", "IN123DE2010A", "US1234A", "EP1A1", "WO2015123456A1"],
)  # fmt: skip
def test_office_forms_are_read(number: str) -> None:
    assert normalize_patent_number(number) == number


@pytest.mark.parametrize("text", ["", "US", "relay", "12345", "10.5555/x1", "ABCDE123"])
def test_other_text_is_not(text: str) -> None:
    assert normalize_patent_number(text) is None
