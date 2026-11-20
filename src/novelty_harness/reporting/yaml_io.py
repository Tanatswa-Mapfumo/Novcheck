"""Lossless safe YAML I/O with emitter-local analysis and optional C parsing."""

from typing import TextIO

import yaml
from pydantic import JsonValue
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


def load_report_yaml(text: str) -> object:
    if _fast_safe_loader is not None:
        try:
            return yaml.load(text, Loader=_fast_safe_loader)
        except (yaml.YAMLError, UnicodeError, ValueError):
            # The Python safe parser also supports escaped lone surrogates.
            # Retry the identical text; retain its original errors and values.
            pass
    return yaml.safe_load(text)
