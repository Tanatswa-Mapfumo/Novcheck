"""ADR-161: the sorter's checks and its control, with made-up answers and no model."""

import asyncio
import json

import pytest

from novelty_harness.ports.web import WebPage
from novelty_harness.research.web_names import fewest, is_only, looks_like_a_name, name_stands_in
from novelty_harness.research.web_pages import GAP, Admitted
from novelty_harness.research.web_sorting import (
    PairAnswer,
    ReadPage,
    Searched,
    Target,
    check_pair,
    choose_pages,
    count_products,
    look_alikes,
    sort_pages,
    sorter_context,
    tally,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner
from scripts import web_sorter_control as control

QUOTE = "It switches itself off as soon as your tyre reaches the pressure you set"


# --- names -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "text", "stands"),
    [
        ("Magna-Tiles", "MagnaTiles™ are fun", True),
        ("Märklin", "a MARKLIN train", True),
        ("Roomba 694", "the Roomba-694 robot", True),
        ("Roomba 694", "the Roomba 69412", False),
        ("Roomba 694", "the Roomba 980", False),
        ("Rega", "a regal look", False),
        ("石头", "新的石头扫地机", True),
        ("A", "A pump", False),
        ("", "A pump", False),
    ],
)
def test_when_a_name_stands_in_a_page(name, text, stands):
    assert name_stands_in(name, text) is stands


def test_a_kind_of_product_is_not_a_name():
    assert is_only("Solar Panel Cleaner", ["solar panel cleaning robot"])
    assert not is_only("Helio Panel Cleaner", ["solar panel cleaning robot"])


@pytest.mark.parametrize(
    ("names", "least"),
    [
        (["Roomba 694", "Roomba 980"], 1),
        (["Fitbit Charge", "Fitbit", "fit-bit"], 1),
        (["Halt", "Strada Halt"], 1),
        (["AirPebble 2", "Norrin AirPebble 2"], 1),
        (["X1 Carbon", "ThinkPad X1 Carbon"], 1),
        (["The Strada Company", "Strada"], 1),
        (["Strada Halt pump", "Strada Halt"], 1),
        (["Strada Halt pump", "Norrin pump"], 2),
        (["Strada", "Halt", "Strada Halt"], 1),
        (["Roomba 694", "694"], 1),
        (["X1", "X1 Carbon"], 1),
        (["S9", "Roomba S9"], 1),
        (["", "!"], 0),
    ],
)
def test_names_that_may_be_one_count_once(names, least):
    assert fewest(names, ["bike pump"]) == least


def test_makers_with_the_same_first_word_are_one():
    makers = ["Strada Pumps Ltd", "Strada B.V.", "strada-pumpen", "Norrin"]
    assert fewest(makers, makers=True) == 2


@pytest.mark.parametrize(
    ("name", "text", "is_name"),
    [
        ("Cordless pump", "Cordless pump for bikes. A cordless pump.", False),
        ("cordless pump", "A cordless pump.", False),
        ("Cordless Pump", "Our cordless pump. Cordless pump!", False),
        ("Cordless pump", "Cordless pump for bikes.", False),
        ("Cordless pump", "Cordless pump | Cordless pump for bikes.", False),
        ("The bike pump", "The bike pump is red. The bike pump is light.", False),
        ("Halt", "The new Halt is here.", True),
        ("Gramwood", "Gramwood is a board. Gramwood wipes clean.", True),
        ("Strada Halt", "Strada Halt is here.", True),
        ("iPump", "iPump", True),
        ("石头", "石头", True),
    ],
)
def test_common_words_are_not_counted_as_a_name(name, text, is_name):
    assert looks_like_a_name(name, text) is is_name


# --- one pair --------------------------------------------------------------------------


def read(words=f"Strada Halt is a pump. {QUOTE}.", title="Strada", **more):
    fields = {"ref": "P1", "address": "https://www.strada.example/", "site": "strada.example"}
    return ReadPage(
        **(fields | {"title": title, "words": words, "day": None} | more), targets=("T",)
    )


def says(name="Strada Halt", quote=QUOTE, relation="SAME_JOB", provider=None, **more):
    product = {"name": name, "provider": provider, "what_it_does": quote}
    fields = {"page": "P1", "target": "T", "relation": relation, "page_kind": "MAKER"}
    return PairAnswer.model_validate(fields | {"products": [product]} | more)


def checked(answer, page=None):
    return check_pair(answer, page or read(), ["bike pump automatic stop"])


def test_same_job_stands_on_a_name_and_a_passage_of_the_page():
    pair = checked(says(provider="Strada"))
    assert (pair.relation, pair.lowered) == ("SAME_JOB", None)
    assert checked(says(provider="Acme")).products[0].provider is None


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (says(name="Torrent"), "name does not stand"),
        (says(name="automatic pump"), "only the kind"),
        (says(quote="It stops by itself at the pressure you set"), "passage does not stand"),
        (says(quote="Strada Halt"), "does not say what"),
        (says(products=[]), "no product"),
    ],
)
def test_code_takes_same_job_back(answer, why):
    words = f"An automatic pump. Strada Halt is a pump. {QUOTE}."
    pair = checked(answer, read(words))
    assert pair.relation == "CANNOT_TELL" and why in (pair.lowered or "") and not pair.products


def test_a_passage_cannot_cross_left_out_text():
    pair = checked(
        says(quote=f"is a pump.{GAP}It stops"), read(f"Strada Halt is a pump.{GAP}It stops")
    )
    assert pair.relation == "CANNOT_TELL"


@pytest.mark.parametrize(
    ("words", "quote"),
    [
        (
            "Halt’s motor stops by itself – at your pressure",
            "Halt's motor stops by itself - at your pressure.",
        ),
        ("Halt stops &amp; waits at the set pressure", "Halt stops & waits at the set pressure"),
        ("Halt stops in the café at pressure", "Halt stops in the cafe\u0301 at pressure"),
        ("Halt 达到设定胎压时会自动停止充气", "达到设定胎压时会自动停止充气"),
        ("Halt\u2122 stops by itself at 100%25", "Halt\u2122 stops by itself at 100%25"),
        ("With Halt you can set it and it stops by itself", "set it and it stops by itself"),
        ("Halt won awards and stops by itself at pressure", "stops by itself at pressure"),
        ("Without an app Halt stops by itself when full", "Halt stops by itself when full"),
        ("Without an app the Halt stops by itself when full", "the Halt stops by itself when full"),
        ("Halt无线泵自动停止充气并发出提示音", "自动停止充气并发出提示音"),
        ("Halt非常安静自动停止充气并发出提示音", "自动停止充气并发出提示音"),
        ("Halt泵达到设定胎压时会自动停止充气非常方便", "达到设定胎压时会自动停止充气"),
        ("Not cheap, but Halt stops by itself when full", "Halt stops by itself when full"),
    ],
)
def test_an_honest_passage_is_not_lost_over_signs(words, quote):
    assert checked(says(name="Halt", quote=quote), read(words)).relation == "SAME_JOB"


def test_a_passage_may_stand_in_the_title():
    title = "Strada Halt - the pump that knows when to stop"
    assert checked(says(quote="the pump that knows when to stop"), read(title=title)).products


@pytest.mark.parametrize(
    "no", ["does not", "doesn't", "doesn\u2019t", "can't", "won't", "cannot", "mustn't"]
)
def test_a_passage_cut_from_after_a_not_does_not_hold(no):
    page = read(f"Strada Halt {no} stop by itself, so keep an eye on the gauge.")
    pair = checked(says(quote="stop by itself, so keep an eye on the gauge"), page)
    assert pair.relation == "CANNOT_TELL" and "not" in (pair.lowered or "")


def test_a_name_given_with_its_article_stands_for_itself():
    page = read("Without an app the Halt stops by itself when full")
    pair = checked(says(name="The Halt", quote="the Halt stops by itself when full"), page)
    assert pair.relation == "SAME_JOB"


def test_a_chinese_not_just_before_the_passage_counts():
    page = read("Halt 达到设定胎压时不会自动停止充气并发出提示音")
    assert (
        checked(says(name="Halt", quote="自动停止充气并发出提示音"), page).relation == "CANNOT_TELL"
    )


def test_a_shop_given_as_the_maker_is_left_out():
    page = read(site="strada.example")
    assert checked(says(provider="Strada", page_kind="SHOP"), page).products[0].provider is None
    assert checked(says(provider="Strada", page_kind="MAKER"), page).products[0].provider


def test_products_of_another_relation_are_dropped():
    pair = checked(says(relation="RELATED"))
    assert pair.relation == "RELATED" and not pair.products


# --- which pages are read --------------------------------------------------------------


def searched(target, *addresses, phrase="bike pump"):
    pages = (WebPage(address=f"https://{a}.example/", title=a, text=a) for a in addresses)
    return Searched(target, phrase, tuple(Admitted(p, None) for p in pages))


def test_every_search_has_its_first_page_read_before_any_second():
    pages, found = choose_pages(
        [Target(target_id=t, job="stops by itself") for t in ("T", "U")],
        [searched("T", "a", "b", "c"), searched("U", "d", "a")],
        most=3,
    )
    assert [(p.title, p.targets) for p in pages] == [
        ("a", ("T", "U")),
        ("d", ("U",)),
        ("b", ("T",)),
    ]
    assert found == {"T": 3, "U": 2}


def test_many_pages_go_in_groups_and_an_unread_target_shows():
    targets = [Target(target_id=t, job="stops by itself") for t in ("T", "U")]
    saved = control.Saved([])
    searches = [searched("T", *(f"s{n}" for n in range(130))), searched("U")]
    result = asyncio.run(sort_pages(SemanticRunner(saved), targets, searches))
    assert result.calls == 6 and len(saved.asked) == 6
    first, second = result.reading
    assert (first.found, first.read, first.unanswered) == (130, 120, 120)
    assert (second.searches, second.found, second.read) == (1, 0, 0)
    assert all(pair.relation == "UNANSWERED" for pair in result.pairs)


def test_what_was_paid_for_is_kept_when_a_later_call_breaks_off():
    class Breaks(control.Saved):
        async def generate_structured(self, **more):
            if len(self.asked) == 1:
                raise RuntimeError("gone")
            return await super().generate_structured(**more)

    first = {
        "answers": [
            {"page": f"P{n}", "target": "T", "relation": "NOT_THIS", "page_kind": "OTHER"}
            for n in range(1, 31)
        ]
    }
    search = searched("T", *(f"s{n}" for n in range(40)))
    target = Target(target_id="T", job="stops by itself")
    result = asyncio.run(sort_pages(SemanticRunner(Breaks([first])), [target], [search]))
    assert (result.broke_off, result.calls) == ("RuntimeError", 2)
    assert tally(result) == {"NOT_THIS": 30, "UNANSWERED": 10}


def test_every_right_product_of_the_control_is_counted():
    result = control.replay([perfect()])
    counts = [count_products(result, f"T{n}").products for n in range(1, 7)]
    assert counts == [3, 2, 2, 0, 3, 0]


def test_other_scripts_are_sent_as_letters():
    _, pages = sorter_context([Target(target_id="T", job="x")], [read("达到设定胎压")])
    assert "达到设定胎压" in pages.text


# --- the control -----------------------------------------------------------------------


def perfect():
    """What a sorter should say, built from the control's own file."""
    data = control.control()
    asked = control.asked()
    pages, _ = choose_pages(*asked)
    by_address = {p["address"]: p for p in data["pages"]}
    answers = []
    for page in pages:
        source = by_address[page.address]
        for target in page.targets:
            names = source["fits"].get(target)
            products = []
            if names:
                sentences = [s.strip() for s in source["text"].split(". ") if names[0] in s]
                best = max(sentences or [source["text"][:80]], key=len)
                products = [{"name": names[0], "provider": None, "what_it_does": best}]
            answers.append(
                {
                    "page": page.ref,
                    "target": target,
                    "relation": "SAME_JOB" if names else "NOT_THIS",
                    "page_kind": "OTHER",
                    "products": products,
                }
            )
    return {"answers": answers}


def scored(*calls):
    return control.score(control.replay(calls))


def test_a_sorter_that_is_right_passes_in_one_call():
    result = scored(perfect())
    assert result["passed"] and result["right_pages"] == 10 and result["calls"] == 1


def test_a_sorter_that_says_yes_to_everything_fails():
    answer = perfect()
    asked = control.asked()
    text = {p.ref: p for p in choose_pages(*asked)[0]}
    for item in answer["answers"]:
        if item["relation"] == "NOT_THIS":
            page = text[item["page"]]
            item["relation"] = "SAME_JOB"
            item["products"] = [
                {
                    "name": page.title,
                    "provider": None,
                    "what_it_does": page.words[:60].rsplit(" ", 1)[0],
                }
            ]
    result = scored(answer)
    assert not result["passed"] and len(result["wrong_pages"]) >= 15


def test_a_sorter_that_says_no_to_everything_fails():
    answer = perfect()
    for item in answer["answers"]:
        item |= {"relation": "NOT_THIS", "products": []}
    result = scored(answer)
    assert not result["passed"] and len(result["missed"]) == 10 and not result["wrong_pages"]


def test_one_wrong_page_is_enough_to_fail_and_two_missed_are_not():
    answer = perfect()
    fits = [i for i in answer["answers"] if i["relation"] == "SAME_JOB"]
    for item in fits[:2]:
        item |= {"relation": "CANNOT_TELL", "products": []}
    assert scored(answer)["passed"]
    fits[2] |= {"relation": "CANNOT_TELL", "products": []}
    assert not scored(answer)["passed"]
    answer = perfect()
    wrong = next(i for i in answer["answers"] if i["relation"] == "NOT_THIS")
    wrong |= {
        "relation": "SAME_JOB",
        "products": fits[0]["products"] or perfect()["answers"][0]["products"],
    }
    assert wrong["page"] == "P1"  # the same page, found for a target it does not fit
    assert scored(answer)["wrong_pages"] == ["w01/T5"]


def test_a_wrong_product_of_a_right_list_fails():
    answer = perfect()
    asked = control.asked()
    ref = next(p.ref for p in choose_pages(*asked)[0] if "smart-feeders" in p.address)
    item = next(i for i in answer["answers"] if i["page"] == ref)
    item["products"].append(
        {
            "name": "Seedbox Live",
            "provider": None,
            "what_it_does": "The cheaper Seedbox Live only streams video",
        }
    )
    assert scored(answer)["wrong_names"] == ["w04/T1: Seedbox Live"]


def test_what_is_left_out_is_asked_once_more_and_then_stays_open():
    whole = perfect()["answers"]
    half = {"answers": whole[:20]}
    assert scored(half, {"answers": whole[20:]})["passed"]
    assert scored(None, {"answers": whole})["passed"]
    result = control.replay([half, None])
    assert (
        result.calls == 2
        and not result.every_read_page_answered
        and tally(result)["UNANSWERED"] == 11
    )
    assert not control.score(result)["passed"]


def test_two_answers_to_one_pair_are_cannot_tell_and_unasked_ones_are_ignored():
    answer = perfect()
    first = answer["answers"][0]
    answer["answers"] += [
        first | {"relation": "NOT_THIS", "products": []},
        first | {"page": "P99"},
        first | {"target": "T9"},
    ]
    result = control.replay([answer])
    assert len(result.pairs) == 31 and result.pairs[0].relation == "CANNOT_TELL"


def test_counting_is_from_same_job_pages_and_at_least():
    result = control.replay([perfect()])
    count = count_products(result, "T1")
    assert (count.products, count.same_job_pages) == (3, 3) and count.providers == 0
    assert count_products(result, "T4").products == 0 and not look_alikes(result, "T4")


def test_one_entry_in_a_wrong_form_costs_only_that_entry():
    answer = perfect()
    answer["answers"][1] = {"page": "P2", "relation": "MAYBE"}
    result = control.replay([answer, None])
    assert tally(result)["UNANSWERED"] == 1
    answer = perfect()
    fits = next(i for i in answer["answers"] if i["relation"] == "SAME_JOB")
    fits["products"] *= 5
    assert scored(answer)["passed"]


def test_a_wrong_maker_on_a_right_page_fails():
    answer = perfect()
    fits = next(i for i in answer["answers"] if i["relation"] == "SAME_JOB")
    fits["products"][0]["provider"] = "Pipwatch"
    assert scored(answer)["wrong_makers"] == ["w01/T1: Pipwatch"]


def test_the_sorter_sees_the_deciding_words_of_every_page():
    pages = {p["address"]: p for p in control.control()["pages"]}
    beyond_the_start = 0
    for page in choose_pages(*control.asked())[0]:
        source = pages[page.address]
        assert source["deciding"]
        assert all(words in page.words for words in source["deciding"]), source["id"]
        start = page.words.split(GAP)[0]
        beyond_the_start += any(words not in start for words in source["deciding"])
    assert beyond_the_start >= 14


def test_the_control_has_the_lengths_of_real_pages():
    lengths = sorted(len(p["text"]) for p in control.control()["pages"])
    assert lengths[3] < 300 and 3_300 < (lengths[14] + lengths[15]) / 2 < 4_300
    assert lengths[-3] < 20_000 < lengths[-2]


def test_the_control_as_frozen():
    data = control.control()
    fits = sum(len(p["fits"]) for p in data["pages"])
    assert (len(data["pages"]), fits) == (30, 10)
    for page in data["pages"]:
        for names in page["fits"].values():
            assert all(name_stands_in(n, page["title"] + " " + page["text"]) for n in names[:1])
        assert page["address"].split("/")[2].endswith(".example")


def test_the_script_needs_three_different_runs(tmp_path, capsys):
    files = [tmp_path / f"{n}.json" for n in range(3)]
    for file in files:
        file.write_text(json.dumps([perfect()]))
    assert control.main(["score", *map(str, files)]) == 0
    assert json.loads(capsys.readouterr().out)["passed"]
    with pytest.raises(SystemExit):
        control.main(["score", str(files[0]), str(files[0]), str(files[1])])
    files[2].write_text(json.dumps([None, None]))
    assert control.main(["score", *map(str, files)]) == 1
