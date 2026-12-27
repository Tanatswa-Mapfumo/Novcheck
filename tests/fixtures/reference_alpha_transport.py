"""Synthetic recorded HTTP for the real reference alpha; no authority stubs."""

import json
import re
from copy import deepcopy

import httpx

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.mcu.reference_models import MCUSourceInventoryV1, ReconciliationConstructionV1
from novelty_harness.ports.models import ContextBlock
from novelty_harness.research.query_taxonomy import QueryFamily
from tests.fixtures.phase2 import attack_responses
from tests.fixtures.phase6 import map_evidence_response, verify_support_response
from tests.fixtures.reference_batch import reference_inputs
from tests.unit.mcu.test_reference_understanding import merged_fixture_plan, review_response
from tests.unit.research.test_search_critique import critic_response

QUALIFIER = "Only indoors."
COMPARATIVE = "The relay controller uses less energy than a fixed timer."


def small_reference_recording():
    idea, left, right = reference_inputs()
    text = idea.original_input + " " + COMPARATIVE
    decompositions = []
    for source in (left, right):
        data = source.model_dump(mode="json")
        for candidate in data["candidates"]:
            candidate["source_support"] = [text]
            if candidate["mcu"]["mcu_id"] == "mcu_control":
                candidate["mcu"]["features"].append({"feature_id": "F3", "concept": COMPARATIVE})
                candidate["mcu"]["intended_effect"] = COMPARATIVE
        for combination in data["combinations"]:
            combination["source_support"] = [text]
        decompositions.append(data)
    responses = attack_responses(
        text,
        candidates=deepcopy(decompositions[0]["candidates"]),
        mechanism=True,
        advantages=[COMPARATIVE],
        combinations=deepcopy(decompositions[0]["combinations"]),
    )
    responses["normalize_idea"]["constraints"] = [QUALIFIER]
    responses["normalize_idea"]["source_attributions"].append(
        {
            "field_path": "constraints.0",
            "supporting_excerpt": QUALIFIER,
        }
    )
    responses["decompose_a"] = decompositions[0]
    responses["decompose_b"] = decompositions[1]
    # Actual reference prompt versions are filled from the trusted model request
    # metadata; reference plan/review replies derive only from supplied native
    # inventory/construction via the existing test helpers, never replace a gate.
    return text, responses


def legacy_view(packet):
    """The fields these replies read, from either packet display.

    The reference profile sends the compact display (compact-role-display-v1, a text
    block); other projections send the packet as JSON. From the compact display only
    the SCOPE row and the first COMPARISONS row are read, and the reply then cites
    the comparison, its source and its version (no passage)."""
    if isinstance(packet, dict):
        return packet
    lines = packet.splitlines()
    shown = json.loads(next(line for line in lines if line.startswith("SCOPE "))[6:])
    first = json.loads(lines[lines.index("COMPARISONS") + 1])
    classification = first["classification"]
    return {
        **shown,
        "phase6_view": {
            "committed_comparisons": [
                {
                    "comparison": {
                        "classification": {
                            "classification_id": classification["classification_id"]
                        },
                        "comparison": {
                            "chain": {
                                "edge": {"mcu_id": classification["mcu_id"]},
                                "source": {"source_id": classification["source_id"]},
                                "version": {"version_id": classification["source_version_id"]}
                                if classification.get("source_version_id")
                                else None,
                            }
                        },
                    },
                    "cited_passages": [],
                }
            ]
        },
    }


def scope(packet, target):
    packet = legacy_view(packet)
    return {
        **{
            key: packet[key]
            for key in (
                "assessment_id",
                "assessment_context_id",
                "phase6_snapshot_id",
            )
        },
        "target_id": target,
    }


def primary_comparison(packet):
    comparison = legacy_view(packet)["phase6_view"]["committed_comparisons"][0]
    chain = comparison["comparison"]["comparison"]["chain"]
    cited = comparison["cited_passages"][0]["passage"] if comparison["cited_passages"] else None
    return comparison, chain, cited


def batch_reply(task, blocks):
    packet = blocks["case_packet"]
    comparison, chain, cited = primary_comparison(packet)
    target = chain["edge"]["mcu_id"]
    comparison_id = comparison["comparison"]["classification"]["classification_id"]
    prosecution = task == "phase7_batch_prosecution"
    items = []
    for selected in blocks["selected_target_ids"]:
        bound = scope(packet, selected)
        if prosecution:
            challenges = []
            if selected == target:
                challenges.append(
                    {
                        **bound,
                        "argument_id": "p7arg_reference_prior",
                        "thesis": "The cited passage may reproduce this relationship.",
                        "effect": "DIRECT_CHALLENGE",
                        "comparison_ids": [comparison_id],
                        "source_ids": [chain["source"]["source_id"]],
                        "source_version_ids": [chain["version"]["version_id"]]
                        if chain["version"]
                        else [],
                        "passage_ids": [cited["passage_id"]] if cited else [],
                    }
                )
            items.append(
                {**bound, "case_id": "p7pro_reference_" + selected, "challenges": challenges}
            )
        else:
            points = []
            if selected == target:
                points.append(
                    {
                        **bound,
                        "defense_id": "p7def_reference_scope",
                        "disposition": "OBJECTION",
                        "thesis": "The scoped comparison requires independent resolution.",
                        "comparison_ids": [comparison_id],
                    }
                )
            items.append({**bound, "case_id": "p7def_reference_" + selected, "points": points})
    return {"items": items}


def rebuttal_reply(blocks):
    packet, other = blocks["case_packet"], blocks["other_case"]
    other_is_prosecution = "challenges" in other
    arguments = other["challenges"] if other_is_prosecution else other["points"]
    role = "DEFENDER" if other_is_prosecution else "PROSECUTOR"
    return {
        **scope(packet, other["target_id"]),
        "rebuttal_id": "p7reb_reference_" + role,
        "role": role,
        "dispute_ids": blocks["selected_disputes"],
        "argument_ids": [
            a["argument_id"] if other_is_prosecution else a["defense_id"] for a in arguments
        ],
        "points": [],
    }


def judge_reply(blocks):
    packet = blocks["case_packet"]
    arguments = [row["argument"] for row in blocks["blinded_arguments"]]
    challenged = [a for a in arguments if a["argument_id"] == "p7arg_reference_prior"]
    if not challenged:
        # Native scheduling also reviews unresolved targets without a material
        # first-pass challenge. Preserve that uncertainty and every argument.
        return {
            **scope(packet, arguments[0]["target_id"]),
            "finding_id": "p7judge_reference_uncertain_" + arguments[0]["target_id"],
            "uncertain_challenge_ids": [a["argument_id"] for a in arguments],
            "proposed_gate_c": "UNASSESSABLE",
            "proposed_gate_d": "UNRESOLVED",
            "reason": "The scoped positions do not resolve this contribution from the evidence.",
        }
    assert len(challenged) == 1, "Fixture requires one actual cited challenge"
    argument = challenged[0]
    # The native validator/classifier must reject this reply unless the real
    # comparison supports its proposed gate. This recording cannot add support.
    return {
        **scope(packet, argument["target_id"]),
        "finding_id": "p7judge_reference_prior",
        "accepted_challenge_ids": [argument["argument_id"]],
        "phase6_basis_ids": argument["comparison_ids"],
        "proposed_gate_c": "DIRECT_ESTABLISHED",
        "proposed_gate_d": "NOT_APPLICABLE_TO_DIRECT",
        "reason": "Resolve the scoped challenge from its cited Phase6 comparison.",
    }


def research_plan(blocks):
    intents, omissions = [], []
    for row in blocks["applicability"]:
        mcu = next(m for m in blocks["mcus"] if m["mcu_id"] == row["mcu_id"])
        concepts = [feature["concept"] for feature in mcu["features"]]
        features = {feature["feature_id"]: feature["concept"] for feature in mcu["features"]}
        relationships = mcu["relationships"]
        relation_text = " ".join(
            features[r["subject"]] + " " + r["relation"] + " " + features[r["object"]]
            for r in relationships
        )
        timer = "Timer" in concepts
        historical = "clock controlled lamp" if timer else "electromechanical relay switch"
        synonym = "time switch lamp actuation" if timer else "transducer relay actuation"
        texts = {
            "DIRECT_CANONICAL": mcu["statement"],
            "SYNONYM_ACRONYM": synonym,
            "FUNCTIONAL": "regulate the control output " + mcu["statement"],
            "MECHANISM": mcu["statement"] + " control circuit",
            "RELATIONSHIP": relation_text,
            "OUTCOME_OBJECTIVE": mcu.get("intended_effect")
            or mcu["statement"] + " output operation",
            "HISTORICAL_TERMINOLOGY": historical,
            "ADJACENT_DOMAIN": "building automation " + mcu["statement"],
            "COMPONENT": " ".join(concepts),
        }
        for family in QueryFamily:
            common = {
                "mcu_id": mcu["mcu_id"],
                "evidence_family": row["evidence_family"],
                "query_family": family.value,
                "rationale": "Search this contribution and perspective",
            }
            if family.value == "COMBINATION":
                relevant = [c for c in blocks["combinations"] if mcu["mcu_id"] in c["member_ids"]]
                for combo in relevant:
                    intents.append(
                        {
                            **common,
                            "query_id": "qry_reference_" + str(len(intents)),
                            "text": combo["statement"]
                            + " "
                            + " ".join(
                                m["statement"]
                                for m in blocks["mcus"]
                                if m["mcu_id"] in combo["member_ids"]
                            ),
                            "concepts": concepts,
                            "combination_id": combo["combination_id"],
                        }
                    )
                if not relevant:
                    omissions.append(
                        {**common, "rationale": "This target has no input-supported combination."}
                    )
            elif family.value not in texts or not texts[family.value]:
                omissions.append(
                    {
                        **common,
                        "rationale": "No discovered named entity is available before retrieval.",
                    }
                )
            else:
                intents.append(
                    {
                        **common,
                        "query_id": "qry_reference_" + str(len(intents)),
                        "text": texts[family.value],
                        "concepts": concepts,
                        "relationship_terms": [r["relation"] for r in relationships]
                        if family.value == "RELATIONSHIP"
                        else [],
                        "historical_terms": [historical]
                        if family.value == "HISTORICAL_TERMINOLOGY"
                        else [],
                    }
                )
    # ADR-054: the reference profile sends one batch per MCU with a planning_scope.
    # ADR-058 part 2: it plans only searchable families (ADR-061: batch v3; ADR-066: batch
    # v4); the applicability block then holds only those rows, so this answer covers them.
    version = (
        "search-strategist-mcu-batch-v4" if "planning_scope" in blocks else "search-strategist-v1"
    )
    return {"prompt_version": version, "intents": intents, "omissions": omissions}


# ADR-071: the intake prompt versions each profile must name. Literal on purpose:
# a recorded answer exists only for the version the profile is expected to send.
EXPECTED_INTAKE_VERSIONS = {
    "intake-v1": {"normalize_idea": "normalization-v1", "assess_sufficiency": "sufficiency-v1"},
    "intake-v2": {"normalize_idea": "normalization-v2", "assess_sufficiency": "sufficiency-v2"},
}


def expected_intake_version(intake_prompts, task, sent):
    """Answer only the version the profile must send; fail loudly on any other."""
    expected = EXPECTED_INTAKE_VERSIONS[intake_prompts][task]
    if sent != expected:
        raise AssertionError(f"{task} named prompt_version {sent!r}; expected {expected!r}")
    return expected


class ReferenceHTTPRecording:
    def __init__(self, *, intake_prompts="intake-v2"):
        self.input_text, self.responses = small_reference_recording()
        # The reference profile sends intake-v2; the product (legacy-v1) path intake-v1.
        self.intake_prompts = intake_prompts
        self.intake_versions = []
        self.tasks = []
        self.requests = []
        self.model_observations = []

    def __call__(self, request):
        self.requests.append(str(request.url))
        if request.url.host == "api.openalex.org":
            index = {}
            for position, word in enumerate(self.input_text.split()):
                index.setdefault(word, []).append(position)
            return httpx.Response(
                200,
                json={
                    "meta": {"count": 1, "next_cursor": None},
                    "results": [
                        {
                            "id": "https://openalex.org/W123",
                            "title": "Earlier sensor and timer control configuration",
                            "doi": "https://doi.org/10.1234/reference-control",
                            "publication_date": "2000-01-02",
                            "publication_year": 2000,
                            "authorships": [],
                            "abstract_inverted_index": index,
                        }
                    ],
                },
            )
        if request.url.host == "api.crossref.org":
            return httpx.Response(200, json={"status": "ok", "message": {"items": []}})
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        payload = json.loads(request.content)
        task = re.search(r"Task: ([^\n]+)\nJSON schema:", payload["messages"][0]["content"]).group(
            1
        )
        assert not task.startswith("phase8"), (
            "Zero-call report profile dispatched a semantic report request"
        )
        raw_blocks = json.loads(payload["messages"][1]["content"])
        blocks = {}
        for block in raw_blocks:
            try:
                blocks[block["label"]] = json.loads(block["text"])
            except json.JSONDecodeError:
                blocks[block["label"]] = block["text"]
        self.tasks.append(task)
        if task in self.responses:
            response = deepcopy(self.responses[task])
            if task in {"normalize_idea", "assess_sufficiency"}:
                # ADR-071: answer only the version this profile must instruct (same
                # contents, no part-kind unknown here); any other version fails loudly.
                sent = re.search(
                    r"\nprompt_version: ([^\n]+)\n", payload["messages"][0]["content"]
                ).group(1)
                self.intake_versions.append((task, sent))
                response["prompt_version"] = expected_intake_version(
                    self.intake_prompts, task, sent
                )
            if task in {"decompose_a", "decompose_b"}:
                response["prompt_version"] = re.search(
                    r"prompt_version=([^; .]+)", payload["messages"][0]["content"]
                ).group(1)
        elif task == "plan_mcu_reconciliation":
            response = merged_fixture_plan(
                MCUSourceInventoryV1.model_validate(blocks["source_inventory"])
            )
        elif task == "review_mcu_structure":
            response = review_response(
                ReconciliationConstructionV1.model_validate(blocks["construction"])
            )
        elif task == "assess_families":
            response = {
                "prompt_version": "family-applicability-v1",
                "assessments": [
                    {
                        "mcu_id": m["mcu_id"],
                        "evidence_family": family.value,
                        "applicability": "POSSIBLY_APPLICABLE",
                        "rationale": "This contribution may occur in this evidence ecosystem",
                        "exclusion_reason": None,
                        "exclusion_basis": None,
                        "exclusion_support": [],
                    }
                    for m in blocks["mcus"]
                    for family in EvidenceFamily
                ],
            }
        elif task == "plan_research":
            response = research_plan(blocks)
        elif task == "criticize_search":
            # ADR-060/ADR-063/ADR-066: the reference profile uses critic v6 (always PASS).
            response = {
                **critic_response(),
                "prompt_version": "search-critic-changed-mcus-v6"
                if "critique_scope" in blocks
                else "search-critic-v6",
                "unlisted_material_count": 0,
                "unlisted_warning_count": 0,
            }
        elif task in {"map_evidence", "verify_support"}:
            # The synthetic earlier abstract contains the literal control,
            # combination, qualifier and comparative statements from the input.
            context = [ContextBlock.model_validate(b) for b in raw_blocks]
            response = (
                map_evidence_response if task == "map_evidence" else verify_support_response
            )(context)
            if task == "verify_support":
                # ADR-056: the reference profile uses the support-verifier-v2 prompt.
                response = {**response, "prompt_version": "support-verifier-v2"}
            else:
                # The reference profile uses the evidence-mapper-v2 prompt.
                response = {**response, "prompt_version": "evidence-mapper-v2"}
        elif task in {"phase7_batch_prosecution", "phase7_batch_defense"}:
            response = batch_reply(task, blocks)
        elif task == "phase7_rebuttal":
            response = rebuttal_reply(blocks)
        elif task == "phase7_judge":
            response = judge_reply(blocks)
        else:
            raise AssertionError("Unexpected actual model task: " + task)
        encoded = json.dumps(response)
        self.model_observations.append(
            {
                "task": task,
                "input_bytes": len(request.content),
                "output_bytes": len(encoded.encode()),
                "blocks": blocks,
            }
        )
        return httpx.Response(
            200,
            json={
                "id": "reference-recorded-" + str(len(self.tasks)),
                "model": "deepseek-v4-pro",
                "choices": [{"finish_reason": "stop", "message": {"content": encoded}}],
            },
        )
