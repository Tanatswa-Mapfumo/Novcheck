"""ADR-153: dates, exclusions and the words that are read."""

from datetime import date

import pytest

from novelty_harness.ports.web import WebPage
from novelty_harness.research.web_pages import (
    GAP,
    Exclusions,
    admit,
    extract,
    same_address,
    site_of,
)

CUTOFF = date(2022, 6, 30)
NONE = Exclusions.of([], [])


def page(day="2021-05-06", text="It stops by itself.", **more):
    fields = {"address": "https://maker.example/a", "title": "A pump", "text": text}
    return WebPage(**(fields | {"stated_date": day} | more))


def outcome(one, **more):
    result = admit([one], **({"cutoff": CUTOFF, "dated_run": True, "exclusions": NONE} | more))
    return result.pages[0].day if result.pages else next(iter(result.dropped))


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2022-06-30", "2022-06-30"),
        ("2022-07-02", "after_cutoff"),
        (None, "undated"),
        ("May 2021", "undated"),
        ("2021-02-31", "undated"),
        ("2022-06-01", "2022-06-01"),  # its whole month lies before the cut-off
        ("2022-01-01", "after_cutoff"),  # may stand for the whole of 2022
    ],
)
def test_dates_on_a_dated_run(day, expected):
    assert outcome(page(day)) == expected


@pytest.mark.parametrize(
    ("more", "expected"),
    [
        ({"text": "New in 2023: two colours."}, "names_a_later_year"),
        ({"title": "Best pumps 2024"}, "names_a_later_year"),
        ({"address": "https://maker.example/2025/a"}, "names_a_later_year"),
        ({"text": "Since 2022. Part 12023."}, "2021-05-06"),
    ],
)
def test_a_later_year_in_the_page_leaves_it_out(more, expected):
    assert outcome(page(**more)) == expected


def test_an_ordinary_run_keeps_undated_pages_and_mistrusts_future_dates():
    ordinary = {"dated_run": False, "exclusions": None}
    assert outcome(page(None), **ordinary) is None
    assert outcome(page("2022-07-02"), **ordinary) is None
    assert outcome(page("2022-06-01", text="Out in 2031"), **ordinary) == "2022-06-01"


def test_a_dated_run_without_an_exclusion_list_is_refused():
    with pytest.raises(ValueError):
        admit([], cutoff=CUTOFF, dated_run=True, exclusions=None)


@pytest.mark.parametrize(
    "more",
    [
        {"address": "https://doi.org/10.5555%2FABC.12"},
        {"text": "See doi 10.5555/abc.12."},
        {"text": "We present The Self-Stopping Púmp of Maker, a study."},
        {"title": "The self stopping pump of maker: a field study | News"},
    ],
)
def test_the_ideas_own_source_is_left_out(more):
    own = Exclusions.of(
        ["https://doi.org/10.5555/abc.12"], ["The self-stopping pump of Maker: a field study"]
    )
    assert outcome(page(**more), exclusions=own) == "excluded"
    assert outcome(page(text="doi 10.5555/abc.123"), exclusions=own) == "2021-05-06"


@pytest.mark.parametrize(("ids", "titles"), [(["10.1"], []), ([], ["Smart pump"]), ([], [""])])
def test_an_exclusion_that_cannot_work_is_refused_not_skipped(ids, titles):
    with pytest.raises(ValueError):
        Exclusions.of(ids, titles)


def test_addresses():
    assert same_address("http://www.Maker.example/a/?utm_source=x&b=2&a=1#top") == (
        same_address("https://maker.example/a?a=1&b=2")
    )
    assert same_address("https://maker.example/a?id=1") != same_address(
        "https://maker.example/a?id=2"
    )
    assert site_of("https://www.maker.example/a") == "maker.example"


def test_the_extract_keeps_the_start_and_the_places_with_the_searched_words():
    far = "The pump stops at the set pressure."
    text = "Start of the page. " + "filler " * 900 + far + " more" * 900
    words = extract(text, ["pump set pressure"], limit=1200)
    assert words.startswith("Start of the page.") and "set pressure" in words
    assert GAP in words and len(words) <= 1200
    assert all(part in text for part in words.split(GAP))
    assert extract("short", ["pump"], limit=1200) == "short"
    plain = extract("filler " * 900, ["pump"], limit=1200)
    assert 900 < len(plain) <= 1200 and GAP not in plain


def test_a_page_cannot_bring_the_gap_sign_itself():
    assert "[…]" not in extract("one […] two", [], limit=100)
