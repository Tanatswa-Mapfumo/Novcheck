"""ADR-156 (Proposed): a Crossref record keeps its abstract, as plain text. Offline."""

import json
import time
from datetime import date
from pathlib import Path

import httpx
import pytest

from novelty_harness.providers.crossref_abstract import ABSTRACT_PROJECTION, abstract_text
from novelty_harness.providers.crossref_pagination import CrossrefRetrievalProvider
from novelty_harness.providers.http import HTTPRuntime
from novelty_harness.research.models import SearchIntent
from novelty_harness.research.retrieval.executor import strategy_for
from tests.unit.providers.test_openalex import no_sleep
from tests.unit.research.test_search_planning import plan_data

WORDS = "the relay opens a gate when the heat is high"

TEX = r"<jats:tex-math>$\frac{x}{2}$</jats:tex-math>"
MATH = "<mml:math><mml:mfrac>\n <mml:mi>x</mml:mi>\n <mml:mn>2</mml:mn>\n</mml:mfrac></mml:math>"


def formula(inside: str) -> str:
    return f"<p>{WORDS} <jats:inline-formula>{inside}</jats:inline-formula> now</p>"


@pytest.mark.parametrize(
    "piece",
    [
        "<p>",
        "<title>   ",
        "<tex-math>",
        "<!--",
        "<a b='",
        "<",
        "<mfrac>",
        "</p>",
        "<sup>1",
        "&lt;p",
    ],
)
def test_a_hostile_abstract_takes_no_time(piece) -> None:
    started = time.monotonic()
    abstract_text(piece * 100_000 + "-->")
    assert time.monotonic() - started < 2


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        (f"<jats:p>{WORDS}</jats:p>", WORDS),
        (f"<jats:title>Abstract</jats:title><jats:p>{WORDS}.</jats:p>", WORDS + "."),
        (
            f"<jats:sec><jats:title>Methods</jats:title><jats:p>{WORDS}</jats:p></jats:sec>",
            "Methods " + WORDS,
        ),
        (f"<p>CO<sub>2</sub> and H<jats:sub>2</jats:sub>O: {WORDS}</p>", f"CO2 and H2O: {WORDS}"),
        (f"{WORDS} at p &lt; 0.05 &amp; more", f"{WORDS} at p < 0.05 & more"),
        (f"{WORDS} if a&lt;b and c&gt;d", f"{WORDS} if a<b and c>d"),
        (f"&lt;p&gt;{WORDS} CO&lt;sub&gt;2&lt;/sub&gt;&lt;/p&gt;", f"{WORDS} CO2"),
        (f'<jats:p>{WORDS} <jats:xref ref-type="bibr">1</jats:xref></jats:p>', f"{WORDS} 1"),
        (f"<jats:p>{WORDS} <jats:tex-math>$x_1$</jats:tex-math></jats:p>", f"{WORDS} x_1"),
        (formula("<jats:alternatives>" + TEX + MATH + "</jats:alternatives>"), f"{WORDS} x/2 now"),
        (formula(TEX + MATH), f"{WORDS} x/2 now"),
        (formula(TEX), f"{WORDS} \\frac{{x}}{{2}} now"),
        (
            formula("<tex-math>\\usepackage{a}\\begin{document}$$k$$\\end{document}</tex-math>"),
            f"{WORDS} k now",
        ),
        (formula(MATH.replace("<mml:mi>x</mml:mi>", "<mml:mn>1</mml:mn>")), f"{WORDS} 1/2 now"),
        (
            formula(
                "<mml:math><mml:msup><mml:mn>10</mml:mn>\n<mml:mrow><mml:mo>-</mml:mo>"
                "<mml:mn>3</mml:mn></mml:mrow></mml:msup></mml:math>"
            ),
            f"{WORDS} 10^-3 now",
        ),
        (
            formula(
                "<math><msup><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mn>2</mn></msup></math>"
            ),
            f"{WORDS} (a+b)^2 now",
        ),
        (f"<p>10<sup>-3</sup> and 2<jats:sup>10</jats:sup> {WORDS}</p>", f"10^-3 and 2^10 {WORDS}"),
        (
            f"<p>Na<sup>+</sup> on the 5<sup>th</sup> day {WORDS}</p>",
            f"Na^+ on the 5th day {WORDS}",
        ),
        (
            formula("<math><mn>2</mn><mfrac><mn>1</mn><mn>2</mn></mfrac></math>"),
            f"{WORDS} 2 1/2 now",
        ),
        (
            formula(
                "<math><munderover><mo>∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow>"
                "<mn>10</mn></munderover></math>"
            ),
            f"{WORDS} ∑ i=1 10 now",
        ),
        (
            formula("<math><mfenced><mn>0.5</mn><mn>1.5</mn></mfenced></math>"),
            f"{WORDS} (0.5, 1.5) now",
        ),
        (formula("<math><mfenced open=[ close=]>1 2</mfenced></math>"), f"{WORDS} [1 2] now"),
        (formula("<math><mrow><mn>5</mn><mspace/><mn>10</mn></mrow></math>"), f"{WORDS} 5 10 now"),
        (
            formula("<math><mrow><mn>5</mn><mtext> </mtext><mn>10</mn></mrow></math>"),
            f"{WORDS} 5 10 now",
        ),
        (formula("<math><msub><mn>10</mn><mn>2</mn></msub></math>"), f"{WORDS} 10_2 now"),
        (formula("<math><mn>0</mn><mo>.</mo><mn>5</mn></math>"), f"{WORDS} 0.5 now"),
        (f"<p>log<sub>2</sub>8 and 5<xref>3</xref> {WORDS}</p>", f"log2 8 and 5 3 {WORDS}"),
        (f"<p>5<sup><xref>3</xref></sup> {WORDS}</p>", f"5 3 {WORDS}"),
        (f"<p>10<sup>–3</sup>, 10<sup>&#x2212;4</sup> {WORDS}</p>", f"10^–3, 10^−4 {WORDS}"),
        (f"<p>2<sup>1</sup>/<sub>2</sub> {WORDS}</p>", f"2 1/2 {WORDS}"),
        (f"<p>10<sup>6</sup>/mL, 10<sup>-3</sup>/s {WORDS}</p>", f"10^6/mL, 10^-3/s {WORDS}"),
        (
            formula(
                "<math><mn>2</mn><mfenced><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow></mfenced>"
                "<mi>c</mi><mfenced open='[' close=\"]\" separators=';'><mn>1</mn><mn>2</mn>"
                "</mfenced><mfenced separators=''><mn>3</mn><mn>4</mn></mfenced></math>"
            ),
            f"{WORDS} 2(a+b)c[1; 2](3 4) now",
        ),
        (
            f"&lt;p&gt;{WORDS} &lt;mml:math&gt;&lt;mml:msup&gt;&lt;mml:mn&gt;10&lt;/mml:mn&gt;"
            "&lt;mml:mn&gt;5&lt;/mml:mn&gt;&lt;/mml:msup&gt;&lt;/mml:math&gt;&lt;/p&gt;",
            f"{WORDS} 10^5",
        ),
        (
            formula("<math><semantics><annotation>$k$</annotation></semantics></math>"),
            f"{WORDS} k now",
        ),
        (formula(MATH + TEX + TEX.replace("x", "y")), None),
        (f"{WORDS} <alternatives>{MATH}<tex-math>$x$ the rest", f"{WORDS} x/2 $x$ the rest"),
        (f"{WORDS} &amp;amp; more&lt;br/&gt;lines <p class=x>on</p>", f"{WORDS} & more lines on"),
        (f"<P>{WORDS} <Span class='x'>micro</Span>meter</P>", f"{WORDS} micrometer"),
        (f"<p>{WORDS} <styled-content style='a'>p</styled-content>H</p>", f"{WORDS} pH"),
        (f"<p><b>Methods</b>We say {WORDS}</p>", f"Methods We say {WORDS}"),
        (f"{WORDS} when x <b and c> d", f"{WORDS} when x <b and c> d"),
        (f"<p>{WORDS}<!-- <p>hidden</p> --> on\x07ly\ud800</p>", f"{WORDS} on ly"),
        (f"<p><![CDATA[{WORDS}]]></p>", WORDS),
        (f"<p>{WORDS} <i>open", f"{WORDS} open"),
        (f"{WORDS} <Tag> &lt;p&gt;end&lt;/p&gt; &lt;name&gt;", f"{WORDS} end <name>"),
        (
            "<p>本文提出一种用于温室的湿度传感器控制方法。</p>",
            "本文提出一种用于温室的湿度传感器控制方法。",
        ),
        ("<p>摘要暂无</p>", None),
        ("<jats:p>Abstract not available.</jats:p>", None),
        ("", None),
        (None, None),
        ({"p": WORDS}, None),
    ],
)
def test_the_words_are_kept_and_the_markup_is_not(markup, text) -> None:
    if text is None and isinstance(markup, str) and "now" in markup:
        # Two LaTeX formulas and one MathML copy: which is which is unknown, so all stay.
        assert "x/2" in str(abstract_text(markup)) and "{y}" in str(abstract_text(markup))
        return
    assert abstract_text(markup) == text


def msup(base: str, raised: str) -> str:
    return f"<math><msup>{base}<mrow>{raised}</mrow></msup><mi>y</mi></math>"


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        ("r<sup>2</sup> = 0.9", "r^2 = 0.9"),
        ("5 m<sup>2</sup>, 3 m<sup>-1</sup>.", "5 m^2, 3 m^-1."),
        ("x<sup>n</sup> + 1", "x^n + 1"),
        ("x<sup>n</sup>+1", "x^n+1"),
        ("x<sup>n+1</sup>", "x^(n+1)"),
        ("e<sup>-kt</sup>", "e^(-kt)"),
        ("e<sup>-k</sup>t", "e^(-k)t"),
        ("e<sup>\u2212<i>kt</i></sup>", "e^(\u2212kt)"),
        ("x<sup>2</sup>y and <i>x<sup>2</sup></i>y", "x^(2)y and x^(2)y"),
        ("x<sup>y<sup>2</sup></sup>", "x^(y^2)"),
        ("x<sup>2</sup><sup>3</sup>", "x^(2)^3"),
        ("x<sup>1.5</sup>.", "x^1.5."),
        ("(a + b)<sup>2</sup>", "(a + b)^2"),
        ("(a + b)<sup>(n)</sup>", "(a + b)^(n)"),
        ("x<sup>(a)(b)</sup>", "x^((a)(b))"),
        ("Ca<sup>2+</sup> and Cl<sup>-</sup>", "Ca^(2+) and Cl^-"),
        ("SO<sub>4</sub><sup>2\u2212</sup>", "SO_4^(2\u2212)"),
        ("Na<sup>+</sup>/K<sup>+</sup>", "Na^+/K^+"),
        ("<sup>14</sup>C dating", "^(14)C dating"),
        ("x<sup>*</sup>y", "x^(*)y"),
        ("25<sup>\u00b0</sup>C", "25\u00b0C"),
        ("25<sup>o</sup>C", "25^(o)C"),
        # A citation: marked when nothing says it is one, apart when a link does.
        ("heat<sup>3</sup> and", "heat^3 and"),
        ("heat<sup>1,2</sup> and", "heat^(1,2) and"),
        ("heat<sup><xref>3</xref></sup> and", "heat 3 and"),
        ("heat<xref><sup>3</sup></xref>, 5<xref><sup>3</sup></xref>", "heat 3, 5 3"),
        ("heat.<sup><xref>3</xref>,<xref>4</xref></sup> And", "heat. 3,4 And"),
        (
            "1<sup>st</sup>, 22<sup>nd</sup>, 3<sup>rd</sup>, 11<sup>th</sup>",
            "1st, 22nd, 3rd, 11th",
        ),
        ("the n<sup>th</sup> step", "the nth step"),
        ("2<sup>th</sup> and 4<sup>nd</sup>", "2^(th) and 4^(nd)"),  # no ordinals
        ("a<sup>th</sup>b", "a^(th)b"),
        ("10<sup>-3</sup>M, 10<sup>6</sup>/mL", "10^(-3)M, 10^6/mL"),
        ("10<sup>6</sup>5", "10^6 5"),
        ("<sup>1</sup>/<sub>2</sub> and 2<sup>1</sup>/<sub>2</sub>", "1/2 and 2 1/2"),
        ("x<sup>1</sup>/<sub>2</sub>", "x^1/2"),
        ("x<sup></sup>y", "xy"),
        ("x<sup>2 and on", "x^2 and on"),
        ("x&lt;sup&gt;2&lt;/sup&gt; y", "x^2 y"),
        ("x\ufdd02\ufdd1", "x2"),  # the two signs used inside are not taken from the text
        (msup("<mi>e</mi>", "<mo>-</mo><mi>k</mi><mi>t</mi>"), "e^(-kt)y"),
        (msup("<mi>x</mi>", "<mn>2</mn>"), "x^(2)y"),
        (msup("<mi>f</mi>", "<mo>\u2032</mo>"), "f\u2032y"),
        (
            "<math><msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup></math>",
            "x_i^2",
        ),
        (
            "<math><msup><msup><mi>x</mi><mn>2</mn></msup><mn>3</mn></msup></math>",
            "(x^2)^3",
        ),
        (
            "<math><mmultiscripts><mi>C</mi><mprescripts/><none/><mn>14</mn></mmultiscripts></math>",
            "^(14)C",
        ),
        (
            "<math><mmultiscripts><mi>C</mi><mn>2</mn><mo>-</mo><mprescripts/><mn>6</mn><mn>14</mn>"
            "</mmultiscripts></math>",
            "_6^(14)C_2^-",
        ),
        # MathML with an empty base or an empty part, as isotopes and ions are often written.
        ("10" + msup("<mrow/>", "<mn>6</mn>"), "10 ^(6)y"),
        ("Ca" + msup("<mi></mi>", "<mn>2</mn><mo>+</mo>"), "Ca ^(2+)y"),
        (msup("<mi>x</mi>", ""), "xy"),
        ("<math><msup>x<mn>2</mn></msup></math>", "x^2"),
        ("<math><msubsup><mi>x</mi><mrow/><mn>2</mn></msubsup></math>", "x^2"),
        ("10<sup> </sup>5, 1<sup></sup>2, 3<sup>&#8203;</sup>4", "10 5, 1 2, 3 4"),
        ("1<sup>&lt;i&gt;&lt;/i&gt;</sup>2, 1<sup>&amp;nbsp;</sup>2", "1 2, 1 2"),
        ("<xref>Eq. 10<sup>-3</sup> m, x<sup>2</sup></xref>", "Eq. 10^-3 m, x^2"),
        ("m<sup>2<xref>3</xref></sup>", "m^(2 3)"),
        ("heat<sup>[<xref>3</xref>\u2013<xref>5</xref>]</sup>", "heat [3\u20135]"),
        ("10<xref><sup>-3</sup></xref>, Ca<sup><xref>2+</xref></sup>", "10^-3, Ca^(2+)"),
        (
            "&lt;math&gt;&lt;mmultiscripts&gt;&lt;mi&gt;C&lt;/mi&gt;&lt;mprescripts/&gt;&lt;none/"
            "&gt;&lt;mn&gt;14&lt;/mn&gt;&lt;/mmultiscripts&gt;&lt;/math&gt;",
            "^(14)C",
        ),
        ("<math><msup><mi>x</mi><mn>2</mn><mspace/></msup></math>", "x^2"),
        ("<math><msup><mi>x</mi><mn>2</mn> and 5 <i>more</i> words", "x^2 and 5 more words"),
        ("<i>x<sup>n+1</i></sup> y and <b>x<sup>n+1</b> y", "x^(n+1) y and x^(n+1) y"),
        ("x<sup>2</sup>&#8290;y", "x^(2)\u2062y"),
        ("the m<sup>2 </sup>area", "the m^2 area"),
        ("k<sub>1</sub><sup>st</sup>", "k_1^(st)"),
        # What is lowered beside something raised has its own mark; elsewhere it reads on.
        ("x<sup>2</sup><sub>i</sub>, y<sub>i</sub><sup>2</sup>", "x^2_i, y_i^2"),
        ("x<sup>2</sup><sub>i</sub>y, <sup>14</sup><sub>6</sub>C", "x^2_(i)y, ^14_(6)C"),
        ("x<sub>n+1</sub><sup>2</sup>, x<sub>n</sub><sup>+1</sup>", "x_(n+1)^2, x_n^+1"),
        ("x<sub>n<sup>2</sup></sub><sup>3</sup>, x<sub>n<sup>2</sup></sub>", "x_(n^2)^3, x_(n^2)"),
        ("e<sup>x<sub>i</sub></sup>, CO<sub>2</sub>, H<sub>2</sub>O", "e^(xi), CO2, H2O"),
        ("10<sub>2</sub><sup>3</sup>, x<sub> </sub><sup>2</sup>", "10_2^3, x ^2"),
        ("x&lt;sub&gt;i&lt;/sub&gt;&lt;sup&gt;2&lt;/sup&gt;", "x_i^2"),
        ("x\ufdd2i\ufdd3<sup>2</sup>", "xi^2"),
        ("x<sub>i</sub>^2, CO<sub>2</sub><sup>\u2122</sup>", "x_i^2, CO2\u2122"),
        ("<sup>1</sup>/<sub>2</sub><sup>3</sup>", "1/2^3"),
        ("x<sup>2</sup><sub>1</sub>, 10<sup>2</sup><sub>3</sub>", "x^2_1, 10^2_3"),
        (
            msup(
                "<msub><mi>x</mi><mrow><mi>n</mi><mo>-</mo><mn>1</mn></mrow></msub>", "<mn>2</mn>"
            ),
            "x_(n-1)^(2)y",
        ),
        ("<math><mfrac><msub><mi>x</mi><mi>i</mi></msub><mn>2</mn></mfrac></math>", "xi/2"),
        # One of the two signs lost on the way: no endless loop, and none in the text.
        ("<tex-math>\\begin{document}<sub>a \\end{document} b</sub></tex-math>", "a"),
        ("<tex-math><sub>a \\begin{document}b</sub> c\\end{document}</tex-math>", "b c"),
        (
            "<sub>x &lt;math&gt;&lt;mi&gt;a&lt;/mi&gt;&lt;annotation&gt;b</sub> c"
            "&lt;/annotation&gt;&lt;/math&gt;",
            "x a",
        ),
        (msup("<msub><mi>x</mi><mi>i</mi></msub>", "<mn>2</mn>"), "x_i^(2)y"),
        ("|x|<sup>2</sup>/<sub>2</sub>, 10<sup>6</sup>/<sub>2</sub>", "|x|^2/2, 10^6/2"),
    ],
)
def test_nothing_raised_reads_as_if_it_were_not(markup, text) -> None:
    assert abstract_text(f"<p>{WORDS}: {markup}</p>") == f"{WORDS}: {text}"


async def crossref_candidates(carry: bool, *abstracts):
    path = Path(__file__).parents[2] / "fixtures/provider_responses/crossref/works.json"
    data = json.loads(path.read_text())
    first = data["message"]["items"][0]
    data["message"]["items"] = [
        first | {"DOI": f"10.5555/x{n}"} | ({} if a is ... else {"abstract": a})
        for n, a in enumerate(abstracts)
    ]
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=data))
    async with httpx.AsyncClient(transport=transport) as client:
        provider = CrossrefRetrievalProvider(HTTPRuntime(client, sleeper=no_sleep))
        if carry:
            provider.carry_abstracts = True
        asked = SearchIntent.model_validate(plan_data()["intents"][0])
        batch = await provider.retrieve(
            intent=asked, strategy=strategy_for(asked), as_of=date(2026, 1, 1)
        )
    return batch.candidates


async def test_each_record_gets_its_own_abstract_and_a_bad_one_costs_nothing_else() -> None:
    rows = await crossref_candidates(
        True, ..., f"<jats:p>{WORDS} one</jats:p>", 7, f"<p>{WORDS} two</p>"
    )
    assert [r.raw_metadata.get("abstract") for r in rows] == [
        None,
        f"{WORDS} one",
        None,
        f"{WORDS} two",
    ]
    assert [r.raw_metadata.get("abstract_projection") for r in rows] == [
        None,
        ABSTRACT_PROJECTION,
        None,
        ABSTRACT_PROJECTION,
    ]


async def test_off_by_default_and_then_nothing_changes() -> None:
    with_it = await crossref_candidates(False, f"<jats:p>{WORDS}</jats:p>")
    without = await crossref_candidates(False, ...)
    assert [c.raw_metadata for c in with_it] == [c.raw_metadata for c in without]
    assert "abstract" not in with_it[0].raw_metadata
