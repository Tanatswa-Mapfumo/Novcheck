"""ADR-117 (Proposed): a marked re-adjudication of a frozen run under a disagreement scope.

The frozen run is loaded and checked in full under the default rules first; only then
are Gate A, Gate D and the verdict policy re-run under the scope with the run's own
validated role and judge answers. No model is called, nothing is written to the store,
and the result never replaces the frozen verdicts: it is a separate, marked record.
"""

from typing import Literal

from pydantic import ConfigDict

from novelty_harness.adjudication.disagreement_scope import DisagreementScope
from novelty_harness.adjudication.frozen import OverallFinding, TargetFinding
from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import VerdictState

READJUDICATION_MARK = "RE-ADJUDICATED UNDER ADR-117; NOT THE FROZEN VERDICT"


class RescopedTarget(ContractModel):
    model_config = ConfigDict(frozen=True)
    target_id: str
    frozen_verdict: VerdictState
    rescoped: TargetFinding


class RescopedAdjudication(ContractModel):
    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["phase7-rescoped-adjudication-v1"] = "phase7-rescoped-adjudication-v1"
    mark: Literal["RE-ADJUDICATED UNDER ADR-117; NOT THE FROZEN VERDICT"] = READJUDICATION_MARK
    adjudication_id: str
    case_id: str
    scope_digest: str
    scope: DisagreementScope
    targets: tuple[RescopedTarget, ...]
    frozen_overall_verdict: VerdictState
    overall_finding: OverallFinding
