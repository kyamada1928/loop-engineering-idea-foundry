import json
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "docs" / "m4-managed-trial" / "bookShelf-m4-5-evaluation.json"
M4_4_ARTIFACT = ROOT / "docs" / "m4-managed-trial" / "bookShelf-m4-managed-trial.json"
APPROVED_HUMAN_SCORES = {
    "EVO-001": {
        "problem_relevance": 5,
        "user_value": 5,
        "specificity": 4,
        "evidence_grounding": 5,
        "implementation_readiness": 4,
        "prioritization_quality": 5,
    },
    "EVO-002": {
        "problem_relevance": 4,
        "user_value": 4,
        "specificity": 5,
        "evidence_grounding": 5,
        "implementation_readiness": 4,
        "prioritization_quality": 4,
    },
    "EVO-003": {
        "problem_relevance": 3,
        "user_value": 3,
        "specificity": 4,
        "evidence_grounding": 5,
        "implementation_readiness": 3,
        "prioritization_quality": 4,
    },
    "EVO-004": {
        "problem_relevance": 3,
        "user_value": 4,
        "specificity": 3,
        "evidence_grounding": 4,
        "implementation_readiness": 2,
        "prioritization_quality": 4,
    },
}
APPROVED_HANDOFF_READINESS = {
    "objective_clear": True,
    "acceptance_criteria_ready": True,
    "out_of_scope_clear": True,
    "risks_dependencies_adequate": True,
    "traceability_sufficient": True,
    "issue_conversion_ready": True,
}


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_schema():
    schema = load_json(ROOT / "schemas" / "m4-evaluation.schema.json")
    Draft202012Validator.check_schema(schema)
    return schema


def validation_errors(payload):
    return list(Draft202012Validator(load_schema()).iter_errors(payload))


def test_m4_5_evaluation_artifact_validates():
    assert validation_errors(load_json(ARTIFACT)) == []


def test_human_scores_remain_exactly_as_approved():
    artifact = load_json(ARTIFACT)

    assert artifact["status"] == "M4_EVALUATION_READY_FOR_HUMAN_REVIEW"
    for review in artifact["human_review"]["proposal_scores"]:
        assert review["scoring_status"] == "COMPLETED"
        assert review["scores"] == APPROVED_HUMAN_SCORES[review["proposal_id"]]
    assert artifact["human_review"]["overall_go_no_go"]["decision"] == "GO"


def test_go_decision_requires_completed_human_evidence():
    artifact = load_json(ARTIFACT)
    artifact["human_review"]["proposal_scores"][0]["scoring_status"] = "PENDING_HUMAN_REVIEW"
    artifact["human_review"]["proposal_scores"][0]["scores"] = {
        key: None for key in APPROVED_HUMAN_SCORES["EVO-001"]
    }

    errors = validation_errors(artifact)

    assert errors


def test_go_decision_requires_all_fixed_conditions():
    artifact = load_json(ARTIFACT)

    artifact["go_no_go_rule"]["recorded_before_human_scoring"] = False
    artifact["automated_evidence"]["trial_classification"] = "M4_MANAGED_TRIAL_PARTIAL"
    artifact["automated_evidence"]["target_repository_mutation_status"] = "modified"

    errors = validation_errors(artifact)

    assert errors


def test_proposal_references_match_m4_4_review_packet():
    artifact = load_json(ARTIFACT)
    trial = load_json(M4_4_ARTIFACT)
    packet_ids = {candidate["proposal_id"] for candidate in trial["quality_review_packet"]}

    assert {candidate["proposal_id"] for candidate in artifact["review_packet"]["proposals"]} == packet_ids
    for score in artifact["human_review"]["proposal_scores"]:
        assert score["proposal_id"] in packet_ids


def test_handoff_evidence_corresponds_to_selected_proposal():
    artifact = load_json(ARTIFACT)
    trial = load_json(M4_4_ARTIFACT)
    selected = trial["handoff_dry_run"]["selected_proposal"]
    handoff = artifact["handoff_quality_review"]

    assert handoff["artifact"]["proposal_id"] == selected
    assert handoff["artifact"]["proposal_id"] in artifact["human_review"]["selected_candidate_ids"]
    assert handoff["artifact"]["validation_status"] == trial["handoff_dry_run"]["validation_result"]["status"]


def test_selected_candidate_is_evo_001_and_handoff_readiness_is_recorded():
    artifact = load_json(ARTIFACT)
    readiness = artifact["human_review"]["handoff_readiness"]

    assert artifact["human_review"]["selected_candidate_ids"] == ["EVO-001"]
    assert {key: readiness[key] for key in APPROVED_HANDOFF_READINESS} == APPROVED_HANDOFF_READINESS
    assert readiness["notes"]


def test_malformed_evaluation_record_fails_closed():
    artifact = load_json(ARTIFACT)
    artifact["human_review"]["proposal_scores"][0]["scores"]["user_value"] = 8

    errors = validation_errors(artifact)

    assert errors


def test_automated_evidence_remains_separate_from_human_scoring():
    artifact = load_json(ARTIFACT)

    assert artifact["automated_evidence"]["trial_classification"] == "M4_MANAGED_TRIAL_PASS"
    assert "scores" not in artifact["automated_evidence"]
    assert all(
        value is not None
        for review in artifact["human_review"]["proposal_scores"]
        for value in review["scores"].values()
    )
