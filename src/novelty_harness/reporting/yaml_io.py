"""Lossless safe YAML I/O with emitter-local analysis and optional C parsing."""

import re
from types import FunctionType
from typing import TextIO, cast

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
