"""The ADR-140 batch scorer: marks fixed before any sample exists (0 calls)."""

import json
from pathlib import Path

import pytest

from scripts import typed_batch_score as score
from tests.unit.mcu.test_typed_decomposition import _with_subs, fold, typed, with_draw


def reading(name="A", status=None, top=("mcu_a", "mcu_b", "mcu_c", "mcu_d"), kind="DEVICE"):
    status = status or {f"{name}:{t}": "part" for t in top}
    return score.Reading(name, True, kind, "AS_ANSWERED", 0, 0, status, tuple(top), 0, 0, True)


def sample(name, targets=6, refusals=(), a=None, b=None, outputs=None, blocking=()):
    return score.Sample(
        name=name,
        targets=targets,
        refusals=tuple(refusals),
        readings={"A": a or reading("A"), "B": b or reading("B")},
        outputs=outputs or {},
        settled=(),
        pairs=(),
        blocking=tuple(blocking),
        set_aside=0,
    )


IDEAS = {**{f"r{i}": "relay" for i in range(5)}, "d02": "D02", "d05": "D05", "d07": "D07"}
IDEAS["d10"] = "D10"


def test_count_marks_pass_on_a_clean_batch_and_a_failed_sample_is_a_miss():
    samples = [sample(f"r{i}", 6) for i in range(5)] + [
        sample(n, 8) for n in ("d02", "d05", "d07", "d10")
    ]
    marks = score.count_marks(samples, {}, IDEAS)
    assert all(marks[m][0] for m in (score.MARKS[2], score.MARKS[5], score.MARKS[6]))
    failed = {"r0": "stopped early (X)", "d02": "stopped early (Y)"}
    marks = score.count_marks([s for s in samples if s.name not in failed], failed, IDEAS)
    assert not marks[score.MARKS[6]][0]  # two ended early
    assert marks[score.MARKS[5]][0]  # 4 equal, the failed one a miss
    refused = [sample(f"r{i}", 6, ["TARGETS_ABOVE_MAXIMUM"] if i < 2 else []) for i in range(5)]
    assert not score.count_marks(refused + samples[5:], {}, IDEAS)[score.MARKS[2]][0]


def test_d07_gold_only_on_an_attached_step_fails_and_a_restating_part_fails():
    a = reading("A", {"A:mcu_a": "part", "A:mcu_s": "attached", "A:mcu_b": "part"})
    d07 = sample("d07", a=a)
    items = {"A:mcu_s": "P1", "A:mcu_a": "WHOLE"}
    labels = {"samples": {"d07": {"idea": "D07", "items": items}}}
    marks = score.label_marks([d07], {}, labels)
    assert not marks[score.MARKS[7]][0]
    assert "P1 not a top-level part" in marks[score.MARKS[7]][1]
    assert not marks[score.MARKS[12]][0]


def test_d02_step_treated_alike_and_a_fold_only_block_fails_mark_11():
    a = reading("A", {"A:mcu_s": "attached", "A:mcu_a": "part"})
    b = reading("B", {"B:op:1": "operation", "B:mcu_a": "part"})
    labels = {"samples": {"d02": {"idea": "D02", "items": {"A:mcu_s": "P4", "B:op:1": "P4"}}}}
    marks = score.label_marks([sample("d02", a=a, b=b)], {}, labels)
    assert marks[score.MARKS[8]] == (True, "treated {'A': 'attached', 'B': 'attached'}")
    relay = [
        sample(
            f"r{i}",
            outputs={"A:mcu_a": ("t1",)},
            blocking=[(1, "PARTS", ("t1",))] if i == 0 else [],
        )
        for i in range(5)
    ]
    sheets = {f"r{i}": {"idea": "relay", "items": {"A:mcu_a": "R1"}} for i in range(5)}
    assert score.label_marks(relay, {}, {"samples": sheets})[score.MARKS[11]][0]
    sheets["r0"]["blocks"] = {"1": "FOLDONLY"}
    assert not score.label_marks(relay, {}, {"samples": sheets})[score.MARKS[11]][0]


def test_the_replay_reads_lifted_parts_an_attached_step_and_the_whole_ideas_features():
    data = json.loads(json.dumps(_with_subs(("mcu_lid", "mcu_meter", "mcu_tank", "mcu_hose"))))
    data = with_draw(data, carried_by=("mcu_cap",))
    folded = fold(typed(data))[0]
    saved = score._with_provenance(folded, "a", data["prompt_version"])
    got = score._reading("A", data, saved)  # as the pipeline saves it (review F3)
    assert got.shape == "LIFTED" and got.replay_matches and got.lifted == 3
    assert not score._reading("A", data, folded).replay_matches  # provenance differs
    assert got.status["A:mcu_draw"] == "attached" and got.status["A:mcu_carbon"] == "part"
    (whole,) = folded.combinations
    assert got.whole_features == len(whole.combination.features) > 0


def test_every_refused_attempt_is_reported_by_kind(tmp_path: Path):
    job = tmp_path / "s1" / "job"
    job.mkdir(parents=True)
    rows = [
        {"task": "decompose_a", "attempt": 1, "native_category": "TYPED_X"},
        {"task": "decompose_b", "attempt": 2, "error_type": "GroundingError"},
    ]
    (job / "recovery-attempts.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    assert score._attempts(job) == (
        ("decompose_a", 1, "TYPED_X"),
        ("decompose_b", 2, "GroundingError"),
    )


def test_a_sample_without_a_finish_check_is_failed_with_its_error_code(tmp_path: Path):
    job = tmp_path / "s1" / "job"
    job.mkdir(parents=True)
    (job / "worker-failure.json").write_text(json.dumps({"error_code": "PROVIDER_FAILURE"}))
    with pytest.raises(score.FailedSample, match="PROVIDER_FAILURE"):
        score.load(job)


def test_word_for_word_fold_doubles_are_counted_after_reconciliation():
    from types import SimpleNamespace

    from novelty_harness.domain.mcu import MCUFeature

    f = MCUFeature
    combination = SimpleNamespace(
        features=(
            f(feature_id="behaviour:A:mcu_p:1", concept="It never runs dry."),
            f(feature_id="behaviour:B:mcu_p:1", concept="it never  runs dry."),
            f(feature_id="step:A:1", concept="Step 1."),
            f(feature_id="carried:A:x:y", concept="Step 1."),
        )
    )
    assert score._doubles(SimpleNamespace(combinations=(combination,))) == 1  # type: ignore[arg-type]


def _job(tmp_path: Path, name: str, rows, saved=(), results=()) -> Path:
    job = tmp_path / name / "job"
    (job / "preparation").mkdir(parents=True)
    (job / "recovery-attempts.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    (job / "model-results.jsonl").write_text("\n".join(json.dumps({"task": t}) for t in results))
    for reading in saved:
        (job / "preparation" / f"mcu_candidates_{reading}.json").write_text("{}")
    return job


def _row(task, attempt, category, retry):
    return {
        "task": task,
        "attempt": attempt,
        "max_attempts": 3,
        "will_retry": retry,
        "native_category": category,
    }


def test_the_retention_categories_are_the_runners_own():
    from novelty_harness.mcu.typed_decomposition import TYPED_NOT_KEPT
    from novelty_harness.web import semantic

    typed_kept = semantic._TYPED_NOTES[TYPED_NOT_KEPT][0]  # pyright: ignore[reportPrivateUsage]
    part_scope = semantic._SCOPE_NOTES[semantic.RETENTION_MESSAGE][0]  # pyright: ignore[reportPrivateUsage]
    assert score.RETENTION_KINDS == {typed_kept, part_scope}


def test_early_ends_at_decomposition_are_counted_by_cause_per_reading(tmp_path: Path):
    kept = next(k for k in score.RETENTION_KINDS if k.startswith("TYPED_"))
    a, b = "decompose_a", "decompose_b"
    jobs = {
        "retention": _job(tmp_path, "s1", [_row(a, 1, "TYPED_X", True), _row(a, 3, kept, False)]),
        "typed": _job(tmp_path, "s2", [_row(b, 3, "TYPED_TOO_MANY", False)], saved="A"),
        "used up": _job(tmp_path, "s3", [_row(a, 3, "NATIVE_GROUNDING_REJECTED", False)]),
        "unreadable": _job(tmp_path, "s4", [_row(a, 2, "STEP_ANSWER_UNREADABLE", False)]),
        "no final": _job(tmp_path, "s5", [_row(a, 1, "TYPED_X", True)], saved="B"),
        "nothing": _job(tmp_path, "s6", []),
        "later": _job(tmp_path, "s7", [_row("align", 3, "X", False)], saved="AB"),
    }
    got = {k: score.early_ends(j, "stopped early (E)") for k, j in jobs.items()}
    assert got["retention"] == {"A": f"retention refusal ({kept})"}
    assert got["typed"] == {"B": "typed refusal (TYPED_TOO_MANY)"}
    assert got["used up"] == {"A": "attempts used up (NATIVE_GROUNDING_REJECTED)"}
    assert got["unreadable"] == {"A": "stopped before the last attempt (STEP_ANSWER_UNREADABLE)"}
    assert got["no final"] == {"A": "no final refusal (stopped early (E))"}
    assert got["nothing"] == {"?": "no decomposition call shows (stopped early (E))"}
    assert got["later"] == {}
    samples = [sample(f"r{i}", 6) for i in range(5)] + [sample(n) for n in ("d02", "d05", "d07")]
    one = {"d10": got["typed"]}
    marks = score.count_marks(samples, {"d10": "x"}, IDEAS, one)
    assert marks[score.MARKS[13]][0] and "typed refusal" in marks[score.MARKS[13]][1]
    by_retention = {"d10": got["retention"]}
    m = score.MARKS[13]
    assert not score.count_marks(samples, {"d10": "x"}, IDEAS, by_retention)[m][0]  # no label

    def files(*said):
        return [{"samples": {"d10": {"ends": {"A": x}}}} for x in said]

    loss = files("LOSS: R2's quote dropped", "LOSS: a quote of R2")
    got_loss = score.count_marks(samples, {"d10": "x"}, IDEAS, by_retention, loss)[m]
    assert got_loss[0] and "retention losses (mark 6 only) ['d10:A" in got_loss[1]
    for said in (("LOSS: x", "DEADEND"), ("DEADEND", "DEADEND"), ("LOSS: x", "")):
        assert not score.count_marks(samples, {"d10": "x"}, IDEAS, by_retention, files(*said))[m][0]
    two = {"d10": got["typed"], "r0": got["used up"]}
    assert not score.count_marks(samples[1:], {"d10": "x", "r0": "y"}, IDEAS, two)[score.MARKS[13]][
        0
    ]
