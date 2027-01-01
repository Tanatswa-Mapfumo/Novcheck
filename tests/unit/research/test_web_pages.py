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
NONE = Exclusions.of([], ["A title that is in no page here"])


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


@pytest.mark.parametrize(
    ("ids", "titles"),
    [
        (["10.1"], ["One two three four"]),
        (["10,123,456"], ["One two three four"]),
        (["US10123456 US10123457"], ["One two three four"]),
        (["10.5555/abc.12, 10.5555/abc.13"], ["One two three four"]),
        (["https://nature.example/articles/s41586"], ["One two three four"]),
        (["10.5555/abc.12,US10123456"], ["One two three four"]),
        (["W2741809807"], ["One two three four"]),
        ([], ["Smart pump"]),
        ([], [""]),
        ([], []),
    ],
)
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


@pytest.mark.parametrize(
    ("listed", "stands"),
    [
        ("arXiv:2101.01234", "https://arxiv.org/abs/2101.01234"),
        ("https://arxiv.org/abs/2101.01234v3", "arxiv.org/pdf/2101.01234v1.pdf"),
        ("2101.01234", "arxiv.org/pdf/2101.01234v1.pdf"),
        ("10.48550/arXiv.2101.01234", "arxiv.org/abs/2101.01234"),
        ("hep-th/9901001", "arxiv.org/abs/hep-th/9901001v2"),
        ("10.1101/2020.01.02.123456", "x.example/10.1101/2020.01.02.123456v1.full"),
        ("10.1038/s41586-020-1234-5", "nature.example/articles/s41586-020-1234-5"),
        ("10.1038/s41586-020-1234-5", "10.1038%252Fs41586-020-1234-5"),
        ("10.1038/s41586-020-1234-5", "10.1038&#47;s41586-\u200b020-1234-5"),
        ("US10123456", "patents.example/patent/US10123456B2/en"),
        ("US10123456B2", "U.S. Patent No. 10,123,456"),
        ("US 10,123,456 B2", "US10123456"),
        ("EP1234567", "EP 1 234 567 B1"),
        ("WO2020123456", "WO 2020/123456 A1"),
        ("WO1999012345", "WO 99/12345"),
        ("US20190123456A1", "US 2019/0123456 A1"),
        ("US 2019/0123456", "US 2019/123456"),
        ("U.S. Patent No. 10,123,456", "US10123456B2"),
        ("US Patent 10,123,456", "US 10\u2019123\u2019456"),
        ("https://patents.google.com/patent/US10123456B2/en", "US 10,123,456 B2"),
        ("USD123456S", "US D123,456 S"),
        ("USRE45123", "US RE45,123 E"),
        ("arXiv: 2101.01234", "arxiv.org/abs/2101.01234"),
        ("arXiv:2101.01234 [cs.CL]", "arxiv.org/abs/2101.01234"),
        ("http://arxiv.org/pdf/2101.01234.pdf", "arXiv 2101.01234"),
        ("https://www.arxiv.org/html/2101.01234v2", "arXiv 2101.01234"),
        ("math/0211159", "math.DG/0211159"),
        ("DOI: 10.5555/abc.12", "10.5555 / abc.12"),
        ("doi:10.48550/arXiv.2101.01234", "arxiv.org/abs/2101.01234"),
        ("http://dx.doi.org/10.48550/arXiv.2101.01234", "arxiv.org/abs/2101.01234"),
        ("https://doi.org/10.5555/abc.12/", "10.5555/abc.12"),
        ("10.5555/abc.12.", "10.5555/abc.12"),
        ("https://arxiv.org/abs/2101.01234/", "arXiv:2101.01234"),
        ("patents.google.com/patent/US10123456B2/de", "US10123456"),
        ("US Pat. number 10,123,456", "US10123456"),
        ("WO 99/12345", "WO1999012345"),
        ("WO2000001234", "WO 00/01234"),
        ("EP0001234", "EP 0 001 234 A1"),
        ("EP0001234", "EP 1234"),
        ("10.1101/2020.01.02.123456v1", "10.1101/2020.01.02.123456v2.full"),
    ],
)
def test_a_listed_number_is_found_in_the_ways_pages_write_it(listed, stands):
    own = Exclusions.of([listed], ["One two three four"])
    assert own.name(f"see {stands} there")
    assert not own.name("see 2101.012345, 12101.01234, US101234567, EP12345678, 10.1038/s41586-0")


@pytest.mark.parametrize(
    ("listed", "ordinary"),
    [
        ("EP0001234", "costs 1,234 euros"),
        ("EP0012345", "zip 12345"),
        ("USRE45123", "there are 45,123 birds"),
        ("WO2000001234", "5.00 1234"),
        ("WO2020001234", "in 2020, 1,234 sold"),
        ("US20190123456", "sold 123456 in 2019"),
    ],
)
def test_ordinary_pages_do_not_vanish(listed, ordinary):
    assert not Exclusions.of([listed], ["One two three four"]).name(ordinary)


@pytest.mark.parametrize(
    "text",
    [
        "Salt and pepper grinders that stop by themselves",
        "salt &amp; pepper grinders that stop by themselves",
        "Salt & pep\u00adper grinders that stop by ...",
        "Salt & pepper\u2122 grinders that stop by themselves",
    ],
)
def test_a_title_is_found_however_the_page_writes_it(text):
    title = "Salt & pepper grinders that stop by themselves"
    assert Exclusions.of([], [title]).name(text)
    assert not Exclusions.of([], [title]).name("Salt and pepper grinders")


def test_blocks_begin_with_a_sentence_so_that_no_not_is_cut_away():
    text = "Intro here. " * 30 + "The pump does not stop by itself. " + "More words here. " * 200
    words = extract(text, ["pump stop itself"], limit=1200)
    for part in words.split(GAP)[1:]:
        assert text[text.index(part) - 2] in ".!?"
    assert "does not stop by itself" in words


def test_a_rare_word_finds_its_place_among_talk_on_the_same_subject():
    talk = "A kettle needs cleaning. Water leaves scale in every kettle. "
    deciding = "The Brimwell holds the chosen temperature for an hour. "
    text = "Menu. Home. " * 80 + talk * 120 + deciding + talk * 60
    job = "A kettle that keeps water at a chosen temperature for an hour"
    assert deciding.strip() in extract(text, [job], limit=2400)
