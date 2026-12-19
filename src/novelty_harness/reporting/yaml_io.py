"""Lossless safe YAML I/O with emitter-local analysis and optional C parsing."""

import re
from collections.abc import Iterator
from types import FunctionType
from typing import Any, TextIO, cast

import yaml
from pydantic import JsonValue
from yaml import emitter, nodes, representer, resolver, serializer
from yaml.emitter import ScalarAnalysis

try:
    from yaml import CSafeLoader
except ImportError:
    _fast_safe_loader = None
else:
    _fast_safe_loader = CSafeLoader


class _ScalarMemoSafeDumper(yaml.SafeDumper):
    """Reuse immutable scalar analysis, never emitted nodes or report authority."""

    _scalar_analyses: dict[tuple[str, bool | None], ScalarAnalysis]

    def analyze_scalar(self, scalar: str) -> ScalarAnalysis:
        if not hasattr(self, "_scalar_analyses"):
            self._scalar_analyses = {}
        key = (scalar, self.allow_unicode)
        analysis = self._scalar_analyses.get(key)
        if analysis is None:
            analysis = super().analyze_scalar(scalar)
            self._scalar_analyses[key] = analysis
        return analysis

    def dispose(self) -> None:
        try:
            super().dispose()
        finally:
            if hasattr(self, "_scalar_analyses"):
                self._scalar_analyses.clear()


def dump_report_yaml(payload: JsonValue, stream: TextIO) -> None:
    # Retain Python SafeDumper's exact quoting/wrapping/Unicode bytes. The C
    # emitter differs on valid report strings and cannot replace this writer.
    yaml.dump(
        payload,
        stream=stream,
        Dumper=_ScalarMemoSafeDumper,
        allow_unicode=True,
        sort_keys=True,
        default_flow_style=False,
    )


# This describes code/configuration only, never report data or native authority.
# Mutated representer/resolver tables or emitter methods disable projection reuse.
_RECIPE_BINDINGS = tuple(
    (module, name)
    for module in (emitter, nodes, representer, resolver, serializer)
    for name, value in vars(module).items()
    if isinstance(value, type) and value.__module__.startswith("yaml")
)


def _recipe_value(value: object) -> object:
    if isinstance(value, FunctionType):
        module = value.__module__
        if type(module) is not str or (module != __name__ and not module.startswith("yaml")):
            raise ValueError("unknown formatter callable")
        closure = tuple(cell.cell_contents for cell in (value.__closure__ or ()))
        if any(not isinstance(item, type) for item in closure):
            raise ValueError("stateful formatter closure")
        return (
            "function",
            id(value),
            id(value.__code__),
            _recipe_value(value.__defaults__),
            _recipe_value(value.__kwdefaults__),
            tuple(id(item) for item in closure),
        )
    if isinstance(value, (classmethod, staticmethod)):
        descriptor = cast("classmethod[object, ..., object] | staticmethod[..., object]", value)
        return type(descriptor).__name__, _recipe_value(descriptor.__func__)
    if isinstance(value, type):
        return "type", id(value)
    if isinstance(value, re.Pattern):
        pattern = cast("re.Pattern[str] | re.Pattern[bytes]", value)
        return "pattern", pattern.pattern, pattern.flags
    if type(value) is dict:
        return "dict", tuple(
            (_recipe_value(key), _recipe_value(item))
            for key, item in cast(dict[object, object], value).items()
        )
    if type(value) in (list, tuple):
        return type(value).__name__, tuple(
            _recipe_value(item) for item in cast(list[object] | tuple[object, ...], value)
        )
    if type(value) is float:
        return "float", value.hex()
    if value is None or type(value) in (str, bytes, bool, int):
        return type(value).__name__, value
    raise ValueError("unknown formatter configuration")


def _yaml_recipe_snapshot() -> tuple[object, ...]:
    bindings = tuple(
        (module.__name__, name, getattr(module, name)) for module, name in _RECIPE_BINDINGS
    )
    classes: dict[type, None] = {}
    for root in (_ScalarMemoSafeDumper, *(value for _, _, value in bindings)):
        if not isinstance(root, type):
            raise ValueError("unknown formatter class")
        for cls in root.__mro__:
            module = cls.__module__
            if (type(module) is str and module.startswith("yaml")) or cls is _ScalarMemoSafeDumper:
                classes[cls] = None
    return (
        _recipe_value(dump_report_yaml),
        _recipe_value(yaml.dump),
        _recipe_value(yaml.dump_all),
        tuple((module, name, _recipe_value(value)) for module, name, value in bindings),
        tuple(
            (
                id(cls),
                tuple(
                    (name, _recipe_value(value))
                    for name, value in vars(cls).items()
                    if not name.startswith("__") or name == "__init__"
                ),
            )
            for cls in classes
        ),
    )


def _initial_yaml_recipe() -> tuple[object, ...] | None:
    try:
        return _yaml_recipe_snapshot()
    except (ValueError, TypeError, RuntimeError, RecursionError, AttributeError):
        return None


_KNOWN_YAML_RECIPE = _initial_yaml_recipe()
_YAML_RECIPE_TOKEN = object()


def known_yaml_recipe() -> object | None:
    """Return a token only for the unchanged fixed formatter; unknown stays uncached."""
    try:
        same = _KNOWN_YAML_RECIPE is not None and _yaml_recipe_snapshot() == _KNOWN_YAML_RECIPE
    except (ValueError, TypeError, RuntimeError, RecursionError, AttributeError):
        return None
    return _YAML_RECIPE_TOKEN if same else None


def load_report_yaml(text: str) -> object:
    if _fast_safe_loader is not None:
        try:
            return yaml.load(text, Loader=_fast_safe_loader)
        except (yaml.YAMLError, UnicodeError, ValueError):
            # The Python safe parser also supports escaped lone surrogates.
            # Retry the identical text; retain its original errors and values.
            pass
    return yaml.safe_load(text)


_ABSENT = object()
_MAP_TAG = "tag:yaml.org,2002:map"
_SEQ_TAG = "tag:yaml.org,2002:seq"
_MERGE_TAG = "tag:yaml.org,2002:merge"


class _MapFrame:
    __slots__ = ("expected", "matched", "pending", "seen")

    def __init__(self, expected: object) -> None:
        self.expected: dict[object, object] | None = (
            cast(dict[object, object], expected) if isinstance(expected, dict) else None
        )
        self.seen: set[object] = set()
        self.matched = 0
        self.pending: object = None  # None: the next node is a key


class _SeqFrame:
    __slots__ = ("expected", "index")

    def __init__(self, expected: object) -> None:
        self.expected: list[object] | None = (
            cast(list[object], expected) if isinstance(expected, list) else None
        )
        self.index = 0


class _Unsupported(Exception):
    """The YAML uses a feature the streamed check does not replay; load it whole."""


def _streamed_match(text: str, expected: object) -> bool:
    """Walk the C parser's events against ``expected`` without building the YAML tree.
    Scalars are resolved and constructed by PyYAML's own resolver and safe constructor,
    as ``CSafeLoader`` does; every event is read even after a difference, so a parse
    error still wins, and every scalar is constructed, so a refused tag still raises.
    Anchors, aliases, merge keys, duplicate keys, non-scalar keys, collection tags
    other than the standard map and seq, and a stream that is not exactly one
    document raise ``_Unsupported``, and the caller loads the text whole."""
    from yaml import events

    constructor: Any = yaml.constructor.SafeConstructor()
    scalar_resolver: Any = resolver.Resolver()
    same = True
    documents = 0
    roots = 0
    stack: list[_MapFrame | _SeqFrame] = []

    def scalar(event: Any) -> object:
        tag: Any = event.tag
        if tag is None or tag == "!":
            tag = scalar_resolver.resolve(nodes.ScalarNode, event.value, event.implicit)
        if tag == _MERGE_TAG:
            raise _Unsupported
        node = nodes.ScalarNode(tag, event.value, style=event.style)
        try:
            constructed: object = constructor.construct_object(node, deep=True)
            return constructed
        finally:
            constructor.constructed_objects.clear()
            constructor.recursive_objects.clear()

    parsed = cast(
        Iterator[Any],
        yaml.parse(text, Loader=_fast_safe_loader or yaml.SafeLoader),  # pyright: ignore[reportUnknownMemberType]
    )
    for event in parsed:
        if isinstance(event, (events.StreamStartEvent, events.StreamEndEvent)):
            continue
        if isinstance(event, events.DocumentStartEvent):
            documents += 1
            if documents > 1:
                raise _Unsupported
            continue
        if isinstance(event, events.DocumentEndEvent):
            continue
        if isinstance(event, events.AliasEvent) or getattr(event, "anchor", None) is not None:
            raise _Unsupported
        if isinstance(event, (events.MappingEndEvent, events.SequenceEndEvent)):
            frame = stack.pop()
            if isinstance(frame, _MapFrame):
                if frame.expected is None or frame.matched != len(frame.expected):
                    same = False
            elif frame.expected is None or frame.index != len(frame.expected):
                same = False
            continue
        top = stack[-1] if stack else None
        if isinstance(top, _MapFrame) and top.pending is None:
            # A mapping key: plain scalars only, each once.
            if not isinstance(event, events.ScalarEvent):
                raise _Unsupported
            key = scalar(event)
            if key in top.seen:
                raise _Unsupported
            top.seen.add(key)
            if top.expected is not None and key in top.expected:
                top.matched += 1
                top.pending = (top.expected[key],)
            else:
                same = False
                top.pending = (_ABSENT,)
            continue
        if isinstance(top, _MapFrame):
            (want,) = cast(tuple[object], top.pending)
            top.pending = None
        elif isinstance(top, _SeqFrame):
            if top.expected is not None and top.index < len(top.expected):
                want = top.expected[top.index]
            else:
                want = _ABSENT
            top.index += 1
        else:
            roots += 1
            want = expected
        if isinstance(event, events.ScalarEvent):
            # Construct every scalar, compared or not, so a refused tag still raises.
            value = scalar(event)
            if want is _ABSENT or value != want:
                same = False
        elif isinstance(event, events.MappingStartEvent):
            if event.tag not in (None, "!", _MAP_TAG):
                raise _Unsupported
            if not isinstance(want, dict):
                same = False
            stack.append(_MapFrame(cast(object, want)))
        elif isinstance(event, events.SequenceStartEvent):
            if event.tag not in (None, "!", _SEQ_TAG):
                raise _Unsupported
            if not isinstance(want, list):
                same = False
            stack.append(_SeqFrame(cast(object, want)))
        else:
            raise _Unsupported
    if documents != 1 or roots != 1 or stack:
        raise _Unsupported
    return same


def report_yaml_matches(text: str, expected: object) -> bool:
    """ADR-097: ``load_report_yaml(text) == expected``, with the same answer and the same
    errors, without holding the whole YAML tree. The C parser's events are compared with
    ``expected`` as they arrive; any parse or construction error, or a feature the
    streamed check does not replay, falls back to the whole load, which then raises or
    answers exactly as before."""
    if _fast_safe_loader is not None:
        try:
            return _streamed_match(text, expected)
        except Exception:  # noqa: BLE001 - any streamed failure is decided by the whole load
            # The streamed check builds scalars in another order than the whole load,
            # so it can meet a different error first; the whole load below raises (or
            # answers) exactly what the old check did.
            pass
    return load_report_yaml(text) == expected
