"""ADR-156 (Proposed): a Crossref abstract as plain text.

Crossref passes on what each publisher deposited: JATS or HTML marks, MathML, LaTeX copies
of formulas, markup escaped twice, or plain text. One pass over the tags, so the time grows
with the length alone.
"""

import html
import re
from collections.abc import Sequence
from typing import Final

from pydantic import JsonValue

ABSTRACT_PROJECTION: Final = "crossref-jats-text-v1"
MAX_MARKUP_CHARS: Final = 50_000
# Fewer words than this are a placeholder ("Abstract not available"), not an abstract.
MIN_ABSTRACT_WORDS: Final = 8
# Scripts written without spaces: two characters count as a word.
_UNSPACED: Final = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")
_CONTROL: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")

# A tag has a name and well-formed attributes, so "a <b and c> d" is text.
_TAG: Final = re.compile(
    r"<(?P<close>/?)(?:[A-Za-z][\w.-]*:)?(?P<name>[A-Za-z][\w.-]*)"
    r"(?:\s+[\w:.-]+\s*=\s*(?:\"[^\"<]*\"|'[^'<]*'|[^\s\"'<>=]+))*\s*(?P<empty>/?)>"
)
_MATH_INLINE: Final = frozenset("mi mn mo mrow mstyle mtext semantics msub mover mpadded".split())
# These stand inside a word or sentence and leave no gap.
_INLINE: Final = _MATH_INLINE | frozenset(
    "italic bold sup sub sc underline overline monospace roman sans-serif strike i b u s em "
    "strong tt small font styled-content named-content span xref ext-link a".split()
)
_HEAVY: Final = frozenset({"bold", "b", "strong"})
_FORMULA: Final = frozenset({"alternatives", "inline-formula", "disp-formula"})
_EMPTY: Final = frozenset({"br", "hr", "break", "graphic", "inline-graphic", "mspace"})
# Tags removed when a publisher sent its markup escaped a second time. Any other name in
# angle brackets is then taken for the publisher's own words.
_ESCAPED: Final = (
    _INLINE
    | _EMPTY
    | _FORMULA
    | frozenset(
        "p sec title div abstract ul ol li list list-item math mfrac msup msubsup msqrt mroot "
        "munder munderover mfenced mtable mtr mtd tex-math annotation".split()
    )
)
_HEADING: Final = re.compile(r"(?:abstract|summary)\s?[.:]?", re.IGNORECASE)
_SIMPLE: Final = re.compile(r"[-+\u2212\u2013]?[\w.,]+")

type _Piece = tuple[str, str]  # the name of the element it came from ("" for text), its text


def abstract_text(markup: JsonValue) -> str | None:
    """The abstract without its markup, every word kept; None if there is none.

    A bare "<" in the text stays, and digits that stood apart are never joined into another
    number: a fraction reads 1/2 and a power 10^-3."""
    if not isinstance(markup, str):
        return None
    text = markup[:MAX_MARKUP_CHARS]
    for start, end in (("<!--", "-->"), ("<?", "?>")):
        text = _without(text, start, end)
    text = _plain(text.replace("<![CDATA[", "").replace("]]>", ""), None)
    # Escaped a second time: tags only if one is closed (or a line break), entities always.
    text = _plain(text, _ESCAPED if "</" in text or "<br" in text else frozenset())
    text = " ".join(_CONTROL.sub(" ", text).split())
    words = len(text.split()) + len(_UNSPACED.findall(text)) // 2
    return text if words >= MIN_ABSTRACT_WORDS else None


def _without(text: str, start: str, end: str) -> str:
    kept: list[str] = []
    at = 0
    while (opened := text.find(start, at)) >= 0 and (closed := text.find(end, opened)) >= 0:
        kept += [text[at:opened], " " if start == "<?" else ""]
        at = closed + len(end)
    return "".join((*kept, text[at:]))


def _plain(markup: str, names: frozenset[str] | None) -> str:
    """The text of the elements, its entities decoded once; ``names`` limits which tags are
    taken for markup."""
    stack: list[tuple[str, list[_Piece]]] = [("", [])]
    open_names: dict[str, int] = {}

    def close(*, forced: bool = False) -> None:
        name, pieces = stack.pop()
        open_names[name] -= 1
        text = _render(name, pieces)
        if name == "sup" and any(kind == "xref" for kind, _ in pieces):
            name = "xref"  # a citation, not a power
        elif forced and name == "tex-math":
            name = ""  # never closed: it may hold the rest of the abstract
        stack[-1][1].append((name, text))

    at = 0
    for tag in _TAG.finditer(markup):
        name = tag["name"].lower()
        if names is not None and name not in names:
            continue
        stack[-1][1].append(("", html.unescape(markup[at : tag.start()])))
        at = tag.end()
        if name in _EMPTY or tag["empty"]:
            stack[-1][1].append((name, " "))
        elif not tag["close"]:
            stack.append((name, _fence(tag[0]) if name == "mfenced" else []))
            open_names[name] = open_names.get(name, 0) + 1
        elif open_names.get(name):
            while stack[-1][0] != name:
                close(forced=True)
            close()
        else:
            stack[-1][1].append(("", " "))
    stack[-1][1].append(("", html.unescape(markup[at:])))
    while len(stack) > 1:
        close(forced=True)
    return _join(stack[0][1])


def _fence(tag: str) -> list[_Piece]:
    """The brackets and the separator a MathML fence draws; "(", ")" and "," if not given."""
    found = re.findall(
        r"\b(open|close|separators)\s*=\s*(?:[\"']([^\"']*)|([^\s>\"']+))", html.unescape(tag)
    )
    given = {name: quoted or bare for name, quoted, bare in found}
    return [("", given.get(k, v)) for k, v in (("open", "("), ("close", ")"), ("separators", ","))]


def _render(name: str, pieces: Sequence[_Piece]) -> str:
    parts = [text for kind, text in pieces if kind and text.strip()]
    if name == "mfrac" and len(parts) == 2:
        return f"{_group(parts[0])}/{_group(parts[1])}"
    if name == "msup" and len(parts) == 2:
        return f"{_group(parts[0])}^{_group(parts[1])}"
    if name == "msubsup" and len(parts) == 3:
        return f"{_join([('', parts[0].strip()), ('sub', parts[1].strip())])}^{_group(parts[2])}"
    if name == "msub" and len(parts) == 2:
        return _join([("", parts[0].strip()), ("sub", parts[1].strip())])
    if name in {"munder", "munderover"}:
        return " ".join(p.strip() for p in parts)
    if name == "mfenced":  # its first three pieces are its brackets and separator
        (_, opened), (_, shut), (_, between) = pieces[:3]
        inside = [text.strip() for _, text in pieces[3:] if text.strip()]
        return opened + f"{between[:1].strip()} ".join(inside) + shut
    if name in {"msqrt", "mroot"}:
        return f"sqrt({' '.join(p.strip() for p in parts)})" if name == "msqrt" else " ".join(parts)
    if name in {"semantics", "math"} and any(
        text.strip() and not kind.startswith("annotation") for kind, text in pieces
    ):  # an annotation is a second copy of the formula, for machines
        pieces = [p for p in pieces if not p[0].startswith("annotation")]
    if name in _FORMULA:  # LaTeX goes only where each has its MathML copy beside it
        kinds = [kind for kind, text in pieces if text.strip()]
        if kinds.count("tex-math") <= kinds.count("math"):
            pieces = [p for p in pieces if p[0] != "tex-math"]
    if name == "tex-math" or name.startswith("annotation"):
        return f" {_latex(''.join(text for _, text in pieces))} "
    if name in _MATH_INLINE:  # line breaks between its elements are layout
        pieces = [p for p in pieces if p[0] or p[1].strip()]
    text = _join(pieces)
    if name == "title" and _HEADING.fullmatch(" ".join(text.split())):
        return " "
    return text if name in _INLINE else f" {text} "


def _join(pieces: Sequence[_Piece]) -> str:
    out: list[str] = []
    last = ""  # the end of what stands so far
    heavy = False
    pieces = [p for p in pieces if p[1]]
    for index, (name, text) in enumerate(pieces):
        if name == "sup" and last.isdigit() and re.match(r"\s*[-+\u2212\u2013\d]", text):
            # 2<sup>1</sup>/<sub>2</sub> is two and a half; 10<sup>6</sup>/mL is a power.
            match pieces[index + 1 : index + 3]:
                case [(_, slash), ("sub", below)] if (
                    slash.strip() in {"/", "\u2044"} and below.strip().isdigit()
                ):
                    text = " " + text.strip()
                case _:
                    text = "^" + text.strip()
        elif last.isdigit() and text[0].isdigit():
            text = ("_" if name == "sub" else " ") + text
        elif heavy and text[0].isupper():  # a bold heading run into its paragraph
            text = " " + text
        out.append(text)
        last = text[-1]
        heavy = name in _HEAVY and len(text) > 3 and (last.islower() or last in ".:")
    return "".join(out)


def _group(text: str) -> str:
    text = " ".join(text.split())
    return text if _SIMPLE.fullmatch(text) else f"({text})"


def _latex(source: str) -> str:
    """The formula itself: without the document some publishers wrap around it."""
    _, begun, body = source.partition("\\begin{document}")
    source = body.partition("\\end{document}")[0] if begun else source
    source = source.strip()
    wrapped = source.startswith("$") and source.endswith("$")
    return source.strip("$").strip() if wrapped else source
