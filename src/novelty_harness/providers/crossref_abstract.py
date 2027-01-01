"""ADR-156 (Proposed): a Crossref abstract as plain text.

Crossref passes on what each publisher deposited: JATS or HTML marks, MathML, LaTeX copies
of formulas, markup escaped twice, or plain text. One pass over the tags; the text read is
bounded, and with it the time.
"""

import html
import re
from collections.abc import Iterator, Sequence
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
        "munder munderover mmultiscripts mprescripts none mfenced mtable mtr mtd tex-math "
        "annotation".split()
    )
)
_SCRIPTS: Final = {"msup": 2, "msubsup": 3}  # how many parts each has
_CLOSING: Final = frozenset(")]}|\u2016\u27e9")
_HEADING: Final = re.compile(r"(?:abstract|summary)\s?[.:]?", re.IGNORECASE)
_SIMPLE: Final = re.compile(r"[-+\u2212\u2013]?[\w.,]+")
# What is raised is held between these two until the whole text is known. Unicode keeps them
# free for such use: they are never characters of a text.
_UP: Final = "\ufdd0"
_DOWN: Final = "\ufdd1"
_RAISED: Final = re.compile(f"[{_UP}{_DOWN}]")
# The same for what is lowered: it needs a mark only beside something raised.
_LOW: Final = "\ufdd2"
_LOW_END: Final = "\ufdd3"
_HELD: Final = f"{_UP}{_DOWN}{_LOW}{_LOW_END}"
_LOWERED: Final = re.compile(f"[{_LOW}{_LOW_END}]")
# Signs without a width, such as MathML's invisible times.
_VISIBLE: Final = re.compile(r"[^\s\x00-\x1f\x7f-\x9f\u200b-\u200d\u2060-\u2064\ufeff]")
_OPEN_END: Final = re.compile(rf"[\u200b-\u200d\u2060-\u2064\ufeff]*(?:[^\W_]|{_UP}|[.,]\w)")
_CHARGE: Final = re.compile(r"[-+\u2212]\d+|\d*[-+\u2212]")  # no citation reads so
# Raised by nature, so they read the same without a mark.
_RAISED_SIGNS: Final = frozenset("\u00b0\u00ba\u00aa\u00ae\u2122\u00a9\u2032\u2033\u2034")
_BARE: Final = f"{_UP}[{''.join(sorted(_RAISED_SIGNS))}]{_DOWN}"
# What makes a lowered part need its mark, after it and before it.
_BEFORE_RAISED: Final = re.compile(rf"(?!{_BARE})[{_UP}^]")
_AFTER_RAISED: Final = re.compile(rf"(?<!{_BARE[:-1]}){_DOWN}_?$")
_LOW_OPEN_END: Final = re.compile(rf"{_OPEN_END.pattern}|{_LOW}")
# A name that carries its own index needs no brackets: x_(n-1)^2, but (2x...)^2.
_INDEXED: Final = re.compile(rf"[^\W\d_]+{_LOW}[^{_HELD}]*{_LOW_END}")
# One number, letter or sign needs no brackets; "-kt" does, or it could read as "-k" times t.
_ONE: Final = re.compile(r"[-+\u2212\u2013]?(?:\d+(?:\.\d+)?|[^\W\d_])|[^\w\s()\[\]{}]")

type _Piece = tuple[str, str]  # the name of the element it came from ("" for text), its text


def abstract_text(markup: JsonValue) -> str | None:
    """The abstract without its markup, every word kept; None if there is none.

    A bare "<" in the text stays, and digits that stood apart are never joined into another
    number: a fraction reads 1/2 and a power 10^-3. Whatever is raised keeps a mark, with
    brackets where its end would be in doubt: e^(-kt), Ca^(2+), ^(14)C. Only an ordinal (5th)
    and a linked citation go without. What is lowered reads on (CO2), but beside something
    raised it has its mark: x_i^2."""
    if not isinstance(markup, str):
        return None
    text = re.sub(f"[{_HELD}]", "", markup[:MAX_MARKUP_CHARS])
    for start, end in (("<!--", "-->"), ("<?", "?>")):
        text = _without(text, start, end)
    text = _plain(text.replace("<![CDATA[", "").replace("]]>", ""), None)
    # Escaped a second time: tags only if one is closed (or a line break), entities always.
    text = _plain(text, _ESCAPED if "</" in text or "<br" in text else frozenset())
    text = " ".join(_CONTROL.sub(" ", text).split())
    text = _marked(" ".join(_with_lowered(text).split()))
    words = len(text.split()) + len(_UNSPACED.findall(text)) // 2
    return text if words >= MIN_ABSTRACT_WORDS else None


def _lower(text: str) -> str:
    """The lowered text between its two signs; the spaces at its ends stand outside."""
    inside = text.strip()
    if not _VISIBLE.search(inside):
        return text
    at = text.index(inside)
    return f"{text[:at]}{_LOW}{inside}{_LOW_END}{text[at + len(inside) :]}"


def _with_lowered(text: str) -> str:
    """The text with "_" before each lowered part that has something raised beside it or in
    it; the others read on. A sign without its partner is dropped."""
    levels: list[list[str]] = [[]]
    at = 0
    for sign in _LOWERED.finditer(text):
        levels[-1].append(text[at : sign.start()])
        at = sign.end()
        if sign[0] == _LOW:
            levels.append([])
        elif len(levels) > 1:
            inside = "".join(levels.pop())
            before = "".join(piece[-4:] for piece in levels[-1][-4:])[-4:]
            raised_next = _BEFORE_RAISED.match(text, at) is not None
            if raised_next or _AFTER_RAISED.search(before) or _RAISED.search(inside):
                open_end = not raised_next and _LOW_OPEN_END.match(text, at) is not None
                clear = _SIMPLE.fullmatch(inside) is not None and not open_end
                levels[-1].append("" if before.endswith("_") else "_")
                inside = inside if clear else f"({inside})"
            levels[-1].append(inside)
    levels[-1].append(text[at:])
    return "".join("".join(level) for level in levels)


def _marked(text: str) -> str:
    """The text with "^" before each raised part, the innermost first."""
    levels: list[list[str]] = [[]]
    for start, piece in _pieces(text):
        if piece == _UP:
            levels.append([])
        elif piece == _DOWN and len(levels) > 1:
            inside = " ".join("".join(levels.pop()).split())
            before = "".join(levels[-1][-2:])[-4:]
            if not _VISIBLE.search(inside):
                levels[-1].append(" " if before[-1:].isdigit() else "")
                continue
            levels[-1].append(_mark(before, inside, _OPEN_END.match(text, start + 1) is not None))
        elif piece != _DOWN:
            levels[-1].append(piece)
    return "".join("".join(level) for level in levels)


def _pieces(text: str) -> Iterator[tuple[int, str]]:
    at = 0
    for sign in _RAISED.finditer(text):
        if sign.start() > at:
            yield at, text[at : sign.start()]
        yield sign.start(), sign[0]
        at = sign.end()
    if at < len(text):
        yield at, text[at:]


def _mark(before: str, raised: str, open_end: bool) -> str:
    if raised in _RAISED_SIGNS or (not open_end and _ordinal(before, raised)):
        return raised
    closed = raised[0] == "(" and raised.find(")") == len(raised) - 1
    if closed or (_ONE.fullmatch(raised) and not open_end):
        return "^" + raised
    return f"^({raised})"


def _ordinal(before: str, raised: str) -> bool:
    """1st, 2nd, 3rd, 4th, 11th; nth after a letter that stands alone."""
    if re.search(r"(?:^|[^\w^])[a-z]$", before):
        return raised == "th"
    if not re.search(r"(?:^|\W)\d+$", before):
        return False
    teen = re.search(r"1\d$", before) is not None
    return raised == ("th" if teen else {"1": "st", "2": "nd", "3": "rd"}.get(before[-1], "th"))


def _raise(text: str) -> str:
    """The raised text between its two signs; a space at its end stands after it."""
    if not _VISIBLE.search(text):
        return " " if text else ""
    return f"{_UP}{text.strip()}{_DOWN}{' ' if text[-1].isspace() else ''}"


def _is_citation(link: str, pieces: Sequence[_Piece]) -> bool:
    """Whether it holds ``link`` elements and, beside them, only signs."""
    return any(kind == link for kind, _ in pieces) and not any(
        re.search(r"\w", text) for kind, text in pieces if kind != link
    )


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

    def close(*, forced: bool = False, endless: bool = False) -> None:
        name, pieces = stack.pop()
        open_names[name] -= 1
        rest = ""
        if forced and name in _SCRIPTS:  # never closed: it may hold the rest of the abstract
            parts = [at for at, p in enumerate(pieces) if p[0] or p[1].strip()]
            end = (*parts[_SCRIPTS[name] :], len(pieces))[0]
            pieces, rest = pieces[:end], _join(pieces[end:])
        text = _render(name, pieces) + rest
        if name == "sup":
            if _is_citation("xref", pieces) and not _CHARGE.fullmatch(text.strip()):
                name, text = "", f" {text.strip()}"  # not a power
            elif endless and text.strip():  # never closed: where it ends is unknown
                text = "^" + text.lstrip()
            elif not endless:
                text = _raise(text)
        elif name == "sub" and not endless:
            text = _lower(text)
        elif name == "xref" and _is_citation("sup", pieces) and text.count(_UP) < 2:
            linked = re.sub(f"[{_HELD}]", "", text).strip()
            text = text if _CHARGE.fullmatch(linked) else f" {linked}"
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
                close(forced=True, endless=name not in _INLINE)
            close()
        else:
            stack[-1][1].append(("", " "))
    stack[-1][1].append(("", html.unescape(markup[at:])))
    while len(stack) > 1:
        close(forced=True, endless=True)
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
    if name in {"msup", "msubsup", "mmultiscripts"}:
        return _scripts(name, [p for p in pieces if p[0] or p[1].strip()])
    if name == "msub" and len(parts) == 2:
        return _join([("", parts[0].strip()), ("sub", _lower(parts[1].strip()))])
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
    if name == "title" and _HEADING.fullmatch(" ".join(_LOWERED.sub("", text).split())):
        return " "
    return text if name in _INLINE else f" {text} "


def _scripts(name: str, parts: Sequence[_Piece]) -> str:
    """A base with what is lowered and raised beside it; any of them may be empty."""
    texts = [text.strip() for _, text in parts]
    if name == "mmultiscripts":  # the base, pairs after it, and pairs that stand before it
        kinds = [kind for kind, _ in parts]
        split = kinds.index("mprescripts") if "mprescripts" in kinds else len(kinds)
        before, after = _pairs(texts[split + 1 :]), _pairs(texts[1:split])
        return _join([*before, ("", "".join(texts[: min(split, 1)])), *after])
    while len(texts) > _SCRIPTS[name] and not texts[-1]:
        texts.pop()
    if len(texts) < 2:
        return "".join(texts)
    if name == "msubsup" and len(texts) == 3:
        return _join([("", texts[0]), ("sub", _lower(texts[1]))]) + _raise(texts[2])
    base = _join([("", text) for text in texts[:-1]])
    return (base if not base or _INDEXED.fullmatch(base) else _group(base)) + _raise(texts[-1])


def _pairs(texts: Sequence[str]) -> list[_Piece]:
    return [
        ("", _raise(text)) if at % 2 else ("sub", _lower(text)) for at, text in enumerate(texts)
    ]


def _join(pieces: Sequence[_Piece]) -> str:
    out: list[str] = []
    last = ""  # the end of what stands so far
    heavy = False
    pieces = [p for p in pieces if p[1]]
    for index, (name, text) in enumerate(pieces):
        if (
            name == "sup"
            and not (last.isalpha() or last in _CLOSING)
            and (above := text.strip(_HELD + " ")).isdecimal()
            and _is_fraction(above, pieces[index + 1 : index + 3], mixed=last.isdigit())
        ):  # 2<sup>1</sup>/<sub>2</sub> is two and a half; 10<sup>6</sup>/mL is a power
            text = (" " if last.isdigit() else "") + above
            pieces[index + 2] = ("sub", _LOWERED.sub("", pieces[index + 2][1]))
        elif last.isdigit() and text.lstrip(_HELD)[:1].isdigit() and text[0] != _UP:
            text = ("_" if name == "sub" else " ") + text
        elif (
            heavy and text.lstrip(_HELD)[:1].isupper() and text[0] != _UP
        ):  # a bold heading run into its paragraph
            text = " " + text
        out.append(text)
        last = text.rstrip(_HELD)[-1:]
        size = len(text) - 2 * text.count(_LOW)
        heavy = name in _HEAVY and size > 3 and (last.islower() or last in {".", ":"})
    return "".join(out)


def _is_fraction(above: str, after: Sequence[_Piece], *, mixed: bool) -> bool:
    """Whether a lowered number follows a slash; after a whole number it must be the larger."""
    match after:
        case [(_, slash), ("sub", below)]:
            below = below.strip(_HELD + " ")
            return (
                slash.strip() in {"/", "\u2044"}
                and below.isdecimal()
                and not (mixed and (len(below), below) <= (len(above), above))
            )
        case _:
            return False


def _group(text: str) -> str:
    text = " ".join(text.split())
    return text if _SIMPLE.fullmatch(_LOWERED.sub("", text)) else f"({text})"


def _latex(source: str) -> str:
    """The formula itself: without the document some publishers wrap around it."""
    _, begun, body = source.partition("\\begin{document}")
    source = body.partition("\\end{document}")[0] if begun else source
    source = source.strip()
    wrapped = source.startswith("$") and source.endswith("$")
    return source.strip("$").strip() if wrapped else source
