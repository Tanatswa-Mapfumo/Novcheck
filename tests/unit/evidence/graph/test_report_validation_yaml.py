"""Real formatting with controlled native joins; this is not an authority proof."""

import contextvars
import io
import json
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest
import yaml

from novelty_harness.domain.reporting import CANONICAL_QUESTIONS
from novelty_harness.evidence.graph import report_store, report_validation
from novelty_harness.reporting import rendering, yaml_io
from novelty_harness.reporting.artifacts import ReportStatusEvent
from novelty_harness.reporting.ir import ReportSection, report_id
from novelty_harness.reporting.plan import QuestionPlan
from novelty_harness.reporting.repository import ReportAuthorityError
from tests.unit.reporting.test_contracts import _compilation
from tests.unit.reporting.test_rendering_digest import shape_report


@pytest.fixture
def formatting_boundary(monkeypatch):
    compilation = _compilation()
    report = shape_report()
    sections = tuple(
        ReportSection(
            scope=report.scope,
            compilation_id=report.compilation_id,
            question_id=index,
            question_label=label,
            question_plan=QuestionPlan(
                question_id=index,
                analytical_thesis="Controlled formatter shape; no novelty finding.",
                subsections=(),
                target_ids=(),
                evidence_refs=(),
                adjudication_refs=(),
                required_limitation_refs=(),
                obligation_ids=(),
            ),
            blocks=(),
        )
        for index, label in enumerate(CANONICAL_QUESTIONS, 1)
    )
    provenance = report.ir.generation_provenance
    report = report.model_copy(
        update={
            "ir": report.ir.model_copy(update={"sections": sections}),
            "approved_versions": provenance.approved_versions,
            "configuration_refs": provenance.configuration_refs,
            "execution_refs": provenance.execution_refs,
        }
    )
    report = report.model_copy(update={"report_id": report_id(report)})
    status = ReportStatusEvent(
        scope=report.scope,
        compilation_id=report.compilation_id,
        event_id="controlled-verified",
        predecessor_id="controlled-drafted",
        expected_state="DRAFTED",
        next_state="VERIFIED",
        reason="Controlled formatting boundary only",
        observed_at=report.accepted_at,
    )
    world = SimpleNamespace(
        report=report,
        calls=[],
        emissions=0,
        json_parses=0,
        yaml_parses=0,
        contexts=[],
        rendered=[],
        after_render=None,
        reject_ir=False,
        reject_parse=False,
        reject_emission=False,
    )

    def bundle(*_):
        world.calls.append("bundle")
        return object()

    def artifacts(*_):
        world.calls.append("artifacts")
        return (SimpleNamespace(document=status),)

    def validate_ir(*_):
        world.calls.append("IR")
        if world.reject_ir:
            raise ValueError("controlled fresh native refusal")

    original_render = rendering.render_compiled_report
    original_dump = rendering.dump_report_yaml
    original_json = json.loads
    original_yaml = rendering.report_yaml_matches

    def entered_emitter(_code, _offset):
        world.emissions += 1
        world.contexts.append(contextvars.copy_context())

    def failed_emitter(payload, _stream):
        class RefusingStream:
            def write(self, _value):
                raise OSError("controlled formatter write failure")

        return original_dump(payload, RefusingStream())

    def parse_json(*args, **kwargs):
        world.json_parses += 1
        return original_json(*args, **kwargs)

    def parse_yaml(*args, **kwargs):
        world.yaml_parses += 1
        if world.reject_parse:
            raise ValueError("controlled safe parser refusal")
        return original_yaml(*args, **kwargs)

    def render(value, **kwargs):
        result = original_render(value, **kwargs)
        world.rendered.append(result)
        return world.after_render(value, result) if world.after_render else result

    monkeypatch.setattr(report_store, "load_report_compilation_in_session", lambda *_: compilation)
    monkeypatch.setattr(report_store, "revalidate_report_bundle_in_session", bundle)
    monkeypatch.setattr(report_store, "load_report_artifacts_in_session", artifacts)
    monkeypatch.setattr(report_store, "report_attempt_state", lambda _: status)
    monkeypatch.setattr(report_validation, "validate_report_ir", validate_ir)
    monkeypatch.setattr(report_validation, "render_compiled_report", render)
    monkeypatch.setattr(json, "loads", parse_json)
    monkeypatch.setattr(rendering, "report_yaml_matches", parse_yaml)

    def invoke():
        with pytest.MonkeyPatch.context() as patch:
            if world.reject_emission:
                patch.setattr(rendering, "dump_report_yaml", failed_emitter)
            return report_validation.validate_compiled_report_in_session(
                None, None, report.compilation_id, world.report
            )

    world.invoke = invoke
    # Observe actual calls without replacing the formatter: an unknown or
    # stateful wrapper must never become eligible merely for the test counter.
    tool = next(i for i in (2, 3, 4, 5, 0, 1) if sys.monitoring.get_tool(i) is None)
    sys.monitoring.use_tool_id(tool, "controlled-report-yaml-call-count")
    try:
        sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, entered_emitter)
        sys.monitoring.set_local_events(
            tool, original_dump.__code__, sys.monitoring.events.PY_START
        )
        original_dump({"probe": "monitoring control"}, io.StringIO())
        assert world.emissions == 1
        world.emissions = 0
        world.contexts.clear()
        yield world
    finally:
        sys.monitoring.set_local_events(tool, original_dump.__code__, 0)
        sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, None)
        sys.monitoring.free_tool_id(tool)


def test_each_native_validation_reuses_only_its_own_yaml_and_still_parses_both_formats(
    formatting_boundary,
):
    world = formatting_boundary
    first, _ = world.invoke()
    second, _ = world.invoke()
    assert first == second == world.report
    assert first is not world.report and second is not first
    assert world.calls == ["bundle", "artifacts", "IR"] * 2
    assert world.json_parses == world.yaml_parses == 2
    assert world.rendered[0] == world.rendered[1]
    assert world.emissions == 2, "each render/parity pair needs one actual YAML transformation"


def test_fresh_native_refusal_never_borrows_previous_formatting_success(formatting_boundary):
    world = formatting_boundary
    world.invoke()
    previous_emissions = world.emissions
    world.reject_ir = True
    with pytest.raises(ReportAuthorityError):
        world.invoke()
    assert world.calls == ["bundle", "artifacts", "IR"] * 2
    assert world.emissions == previous_emissions


@pytest.mark.parametrize("outcome", ["success", "parser_failure", "emitter_failure"])
def test_copied_context_cannot_repopulate_or_reuse_a_finished_validation(
    formatting_boundary, outcome
):
    world = formatting_boundary
    world.reject_parse = outcome == "parser_failure"
    world.reject_emission = outcome == "emitter_failure"
    if outcome == "success":
        world.invoke()
    else:
        with pytest.raises(ReportAuthorityError if world.reject_parse else OSError):
            world.invoke()
    copied = world.contexts[0]
    world.reject_parse = world.reject_emission = False
    before = world.emissions
    first = copied.run(rendering.render_compiled_report, world.report)
    second = copied.run(rendering.render_compiled_report, world.report)
    assert first == second
    assert world.emissions == before + 2


@pytest.mark.parametrize("kind", ["json", "yaml", "markdown", "scope"])
def test_rehashed_caller_renditions_cannot_poison_expected_yaml(formatting_boundary, kind):
    world = formatting_boundary

    def tamper(report, rendered):
        if kind == "scope":
            return replace(
                rendered, scope=rendered.scope.model_copy(update={"assessment_id": "asm_foreign"})
            )
        if kind == "json":
            payload = report.model_dump(mode="json")
            payload["ir"]["report_limitations"] = ["forged visible content"]
            text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        elif kind == "yaml":
            text = rendered.yaml + "\n# forged visible content\n"
        else:
            text = rendered.markdown + "\nforged visible content"
        digest = rendering._digest(report, rendered.renderer_version, kind, text)
        return replace(rendered, **{kind: text, kind + "_digest": digest})

    world.after_render = tamper
    with pytest.raises(ReportAuthorityError):
        world.invoke()
    assert world.json_parses == world.yaml_parses == 1


@pytest.mark.parametrize("change", ["different_value", "aliased_containers", "cycle", "nan"])
def test_json_like_inputs_with_different_yaml_semantics_use_the_original_emitter(
    formatting_boundary, change
):
    world = formatting_boundary

    def check(report, rendered):
        payload = report.model_dump(mode="json")
        if change == "different_value":
            payload["ir"]["report_limitations"] = ["new actual value, unchanged claimed report ID"]
        elif change == "aliased_containers":
            shared = []
            payload["ir"]["source_dependency_manifest"] = shared
            payload["ir"]["report_artifact_dependencies"] = shared
        elif change == "cycle":
            payload["ir"]["report_limitations"] = payload
        else:
            payload["ir"]["report_limitations"] = float("nan")
        expected = yaml.safe_dump(
            payload, allow_unicode=True, sort_keys=True, default_flow_style=False
        )
        assert rendering._yaml_text(payload) == expected
        return rendered

    world.after_render = check
    world.invoke()


@pytest.mark.parametrize("change", ["string_value", "mapping_key", "mapping", "sequence"])
def test_unknown_subclasses_keep_original_emitter_refusal(formatting_boundary, change):
    world = formatting_boundary

    class Text(str):
        pass

    class Mapping(dict):
        pass

    class Sequence(list):
        pass

    def check(report, rendered):
        payload = report.model_dump(mode="json")
        if change == "string_value":
            payload["report_id"] = Text(payload["report_id"])
        elif change == "mapping_key":
            payload[Text("ir")] = payload.pop("ir")
        elif change == "mapping":
            payload = Mapping(payload)
        else:
            payload["ir"]["report_limitations"] = Sequence()
        with pytest.raises(yaml.representer.RepresenterError):
            rendering._yaml_text(payload)
        return rendered

    world.after_render = check
    world.invoke()


@pytest.mark.parametrize("change", ["wrapper", "underlying_dump", "representer_configuration"])
def test_changed_formatter_recipe_is_not_replaced_by_an_earlier_projection(
    formatting_boundary, monkeypatch, change
):
    world = formatting_boundary
    original = rendering.dump_report_yaml
    original_yaml_dump = yaml_io.yaml.dump

    def change(_report, rendered):
        if change == "wrapper":

            def emit(payload, stream):
                stream.write("# changed formatter\n")
                return original(payload, stream)

            monkeypatch.setattr(rendering, "dump_report_yaml", emit)
        elif change == "underlying_dump":

            def dump(payload, stream=None, **kwargs):
                stream.write("# changed underlying emitter\n")
                return original_yaml_dump(payload, stream=stream, **kwargs)

            monkeypatch.setattr(yaml_io.yaml, "dump", dump)
        else:

            def represent(dumper, value):
                return dumper.represent_scalar("tag:yaml.org,2002:str", value + " changed")

            monkeypatch.setitem(yaml_io._ScalarMemoSafeDumper.yaml_representers, str, represent)
        return rendered

    world.after_render = change
    with pytest.raises(ReportAuthorityError):
        world.invoke()


@pytest.mark.parametrize(
    "payload,text,expected",
    [
        (1, "10", False),
        (10, "1", False),
        ({"last": "valueZ"}, '{"last":"valueA"}', False),
        ({"last": "value"}, '{"last":"value"} ', False),
        ({"last": "value"}, '{"last":"value"}', True),
        (-0.0, "0.0", False),
        (1, "1.0", False),
        ([1, 2], "[2,1]", False),
        ({"é雪": "\ud800\x00😀"}, '{"\\u00e9\\u96ea":"\\ud800\\u0000\\ud83d\\ude00"}', True),
        ({1: "typed key"}, '{"1":"typed key"}', False),
    ],
)
def test_projection_identity_requires_complete_exact_current_json(payload, text, expected):
    assert rendering._same_json_payload(payload, text) is expected


def test_nested_native_validation_owns_its_projection_and_restores_the_outer_scope(
    formatting_boundary,
):
    world = formatting_boundary
    inside = False

    def nested(_report, rendered):
        nonlocal inside
        if not inside:
            inside = True
            try:
                world.invoke()
            finally:
                inside = False
        return rendered

    world.after_render = nested
    world.invoke()
    assert world.calls == ["bundle", "artifacts", "IR"] * 2
    assert world.emissions == 2
    assert world.json_parses == world.yaml_parses == 2
