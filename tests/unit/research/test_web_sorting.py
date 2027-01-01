"""ADR-161: the sorter's checks and its control, with made-up answers and no model."""

import json

import pytest

from novelty_harness.ports.web import WebPage
from novelty_harness.research.web_names import distinct, is_only, key_of, name_stands_in
from novelty_harness.research.web_pages import GAP, Admitted
from novelty_harness.research.web_sorting import (
    PairAnswer,
    ReadPage,
    Searched,
    check_pair,
    choose_pages,
    count_products,
    look_alikes,
    tally,
)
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


def test_names_that_may_be_one_product_count_once():
    names = ["Roomba 694", "Roomba 980", "Fitbit Charge", "Fitbit", "fit-bit", "3 4"]
    assert distinct(map(key_of, names)) == ("34", "fitbit", "roomba")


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
        (says(quote=QUOTE.upper()), "passage does not stand"),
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


def test_products_of_another_relation_are_dropped():
    pair = checked(says(relation="RELATED"))
    assert pair.relation == "RELATED" and not pair.products


# --- which pages are read --------------------------------------------------------------


def searched(target, *addresses, phrase="bike pump"):
    pages = (WebPage(address=f"https://{a}.example/", title=a, text=a) for a in addresses)
    return Searched(target, phrase, tuple(Admitted(p, None) for p in pages))


def test_every_search_has_its_first_page_read_before_any_second():
    pages, left = choose_pages([searched("T", "a", "b", "c"), searched("U", "d", "a")], most=3)
    assert [(p.title, p.targets) for p in pages] == [
        ("a", ("T", "U")),
        ("d", ("U",)),
        ("b", ("T",)),
    ]
    assert left == 1


# --- the control -----------------------------------------------------------------------


def perfect():
    """What a sorter should say, built from the control's own file."""
    data = control.control()
    _, searches = control.asked()
    pages, _ = choose_pages(searches)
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
    data = control.control()
    _, searches = control.asked()
    text = {p.ref: p for p in choose_pages(searches)[0]}
    for item in answer["answers"]:
        if item["relation"] == "NOT_THIS":
            page = text[item["page"]]
            item["relation"] = "SAME_JOB"
            item["products"] = [
                {"name": page.title, "provider": None, "what_it_does": page.words[:60]}
            ]
    result = scored(answer)
    assert not result["passed"] and len(result["wrong_pages"]) == 21 and data["pages"]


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
    _, searches = control.asked()
    ref = next(p.ref for p in choose_pages(searches)[0] if "smart-feeders" in p.address)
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
    assert result.calls == 2 and not result.complete and tally(result)["UNANSWERED"] == 11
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


def test_a_maker_without_a_named_provider_counts_by_its_site():
    answer = perfect()
    for item in answer["answers"]:
        item["page_kind"] = "MAKER"
    assert count_products(control.replay([answer]), "T2").providers == 2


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
