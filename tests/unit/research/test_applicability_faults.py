"""ADR-075 rank 8: the family-matrix re-ask names the rows at fault."""

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research import applicability as module
from novelty_harness.research.applicability_faults import MATRIX, RULE, matrix_faults
from novelty_harness.research.models import EvidenceFamilyAssessment
from novelty_harness.runtime.semantic.fault_text import describe
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase3 import applicability_response
from tests.fixtures.step_reask import instruction
from tests.unit.research.test_step_reask_families import assess, missing_row


def rows(data):
    return [
        EvidenceFamilyAssessment.model_validate(
            {k: v for k, v in row.items() if k not in {"exclusion_basis", "exclusion_support"}}
        )
        for row in data["assessments"]
    ]


def test_the_matrix_message_is_the_noted_one():
    assert MATRIX in module.FAMILY_NOTES


def test_missing_repeated_and_unknown_rows_are_named_by_position_and_enum():
    mcus = make_fixture().graph.mcus
    data = applicability_response()
    last = data["assessments"].pop()
    data["assessments"].append(dict(data["assessments"][0]))
    data["assessments"].append(dict(data["assessments"][1], mcu_id="mcu_zzsecretzz"))
    found = matrix_faults(MATRIX, rows(data), mcus)
    index = [m.mcu_id for m in mcus].index(last["mcu_id"])
    assert found == (
        f"assessments[{len(data['assessments']) - 2}]: repeats the row of assessments[0]",
        f"assessments[{len(data['assessments']) - 1}]: its mcu_id is not a supplied MCU ID",
        f"mcus[{index}]: no row for {EvidenceFamily(last['evidence_family']).value}",
    )
    assert not any("zzsecretzz" in item for item in found)


def test_a_complete_matrix_and_other_messages_blame_nothing():
    mcus = make_fixture().graph.mcus
    assert matrix_faults(MATRIX, rows(applicability_response()), mcus) == ()
    assert matrix_faults("other", rows(missing_row()), mcus) == ()


async def test_the_reask_names_the_missing_row():
    data = applicability_response()
    last = data["assessments"][-1]
    mcus = make_fixture().graph.mcus
    index = [m.mcu_id for m in mcus].index(last["mcu_id"])
    _, provider, log = await assess(missing_row())
    text = instruction(provider.requests[1])
    item = f"mcus[{index}]: no row for {EvidenceFamily(last['evidence_family']).value}"
    assert describe((item,), RULE) in text
    assert "Items at fault" not in instruction(provider.requests[0])
    assert [r.category for r in log.records] == ["FAMILY_MATRIX"]


async def test_a_raising_locator_keeps_the_fixed_note(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("locator failed")

    monkeypatch.setattr(module, "matrix_faults", boom)
    _, provider, _ = await assess(missing_row())
    text = instruction(provider.requests[1])
    assert module.FAMILY_NOTES[MATRIX][1] in text and "Items at fault" not in text


async def test_first_request_bytes_are_unchanged(monkeypatch):
    _, with_detail, _ = await assess(missing_row())
    original = module.run_step_reask

    async def without_detail(*args, **kwargs):
        kwargs.pop("detail", None)
        return await original(*args, **kwargs)

    monkeypatch.setattr(module, "run_step_reask", without_detail)
    _, plain, _ = await assess(missing_row())
    assert repr(with_detail.requests[0]) == repr(plain.requests[0])
    assert "Items at fault" not in instruction(plain.requests[1])
