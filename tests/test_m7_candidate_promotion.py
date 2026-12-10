import copy
import json
from pathlib import Path

import pytest

from scripts.m7_candidate_promotion import (
    CandidatePromotionError,
    build_candidate_review_packet,
    build_recovered_context_review_packet,
    build_return_deadline_theater_product_definition,
    promote_human_defined_candidate,
    prepare_selected_candidate_bootstrap,
    record_human_candidate_selection,
)


ROOT = Path(__file__).resolve().parents[1]
FINAL_COMPARISON = ROOT / "docs" / "m3-evaluation" / "m3-final-2026-08-13-001-comparison.json"
FIXTURE_HANDOFF = ROOT / "schemas" / "examples" / "common-handoff.new-project.valid.json"
PRODUCT_DEFINITION = ROOT / "docs" / "m7-3a3-return-deadline-theater-product-definition.json"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_candidate_review_packet_uses_real_canonical_new_product_evidence():
    packet = build_candidate_review_packet(FINAL_COMPARISON)

    assert packet["source_system"] == "idea-foundry"
    assert packet["source_run"] == "m3-final-2026-08-13-001"
    assert packet["source_artifact"] == "docs/m3-evaluation/m3-final-2026-08-13-001-comparison.json"
    assert packet["schema_validation"]["schema"] == "m3-evaluation-run.schema.json"
    assert packet["schema_validation"]["status"] == "valid"
    assert packet["selection_required"] is True
    assert {candidate["candidate_id"] for candidate in packet["candidates"]} == {"IDEA-2026-003", "IDEA-2026-004"}
    assert all(candidate["source_track"] == "new-product-discovery" for candidate in packet["candidates"])
    assert all(candidate["repository_name_suggestion"] for candidate in packet["candidates"])


def test_review_packet_marks_missing_productization_fields_unknown():
    packet = build_candidate_review_packet(FINAL_COMPARISON)
    candidate = next(item for item in packet["candidates"] if item["candidate_id"] == "IDEA-2026-003")

    assert candidate["title"] == "Recombined: Return Deadline Theater"
    assert candidate["product_concept"] == "unknown"
    assert candidate["target_user"] == "unknown"
    assert candidate["implementation_scope"] == "unknown"
    assert "No productized-idea artifact is committed for this candidate." in candidate["unresolved_risks"]
    assert candidate["bootstrap_eligible"] is False


def test_recovered_context_packet_preserves_unknowns_and_cites_provenance():
    packet = build_recovered_context_review_packet(FINAL_COMPARISON)
    candidate = next(item for item in packet["candidates"] if item["candidate_id"] == "IDEA-2026-003")

    assert packet["packet_id"] == "M7-3A2-m3-final-2026-08-13-001-recovered-context-review"
    assert packet["historical_source_artifacts_read_only"] is True
    assert candidate["recovered_context"]["title"]["value"] == "Recombined: Return Deadline Theater"
    assert candidate["recovered_context"]["title"]["provenance"] == [
        "docs/m3-evaluation/m3-final-2026-08-13-001-comparison.json#themes/familiar-consumer-friction/human_judgment_notes/2"
    ]
    assert candidate["recovered_context"]["product_concept"]["value"] == "unknown"
    assert candidate["recovered_context"]["product_concept"]["provenance"] == []
    assert "product_concept" in candidate["unresolved_unknowns"]
    assert candidate["productization_evidence"]["productized_idea_artifact_found"] is False
    assert candidate["classification"] == "NEEDS_HUMAN_PRODUCT_DEFINITION"
    assert candidate["bootstrap_eligible"] is False


def test_recovered_context_packet_keeps_idea_2026_004_identity_ambiguous():
    packet = build_recovered_context_review_packet(FINAL_COMPARISON)
    candidate = next(item for item in packet["candidates"] if item["candidate_id"] == "IDEA-2026-004")

    assert candidate["identity_status"] == "identity_ambiguous"
    assert candidate["classification"] == "IDENTITY_AMBIGUOUS"
    assert candidate["bootstrap_eligible"] is False
    assert candidate["recovered_context"]["title"]["value"] == "unknown"
    assert candidate["identity_resolution"]["conclusion"] == "identity_ambiguous"
    assert candidate["identity_resolution"]["observed_titles"] == [
        "Stranger: Queue Shape Sense",
        "Stranger: Tiny Repair Signals",
    ]
    assert "IDEA-2026-004 appears with two different titles in separate source themes." in candidate["reason"]


def test_recovered_context_packet_selection_boundary_is_human_only_without_repository_approval():
    packet = build_recovered_context_review_packet(FINAL_COMPARISON)

    assert packet["human_decision_boundary"]["candidate_selection"] == "human_only"
    assert packet["human_decision_boundary"]["repository_approval_implied_by_selection"] is False
    assert packet["external_mutation_flags"] == {
        "github_repository_created": False,
        "local_directory_created": False,
        "scaffold_written": False,
        "fleet_state_altered": False,
        "initial_issue_created": False,
    }


def test_test_fixture_cannot_become_live_candidate_accidentally():
    fixture = load_json(FIXTURE_HANDOFF)

    with pytest.raises(CandidatePromotionError, match="canonical New Product review packet"):
        record_human_candidate_selection(fixture, selected_candidate_id="M-01", selected_by="operator")


def test_human_candidate_selection_is_required_before_promotion():
    packet = build_candidate_review_packet(FINAL_COMPARISON)

    with pytest.raises(CandidatePromotionError, match="human candidate selection"):
        prepare_selected_candidate_bootstrap(packet, selection=None)


def test_human_selection_records_traceability_without_repository_approval():
    packet = build_candidate_review_packet(FINAL_COMPARISON)

    selection = record_human_candidate_selection(packet, selected_candidate_id="IDEA-2026-004", selected_by="operator")

    assert selection["selection_type"] == "human_candidate_selection"
    assert selection["selected_candidate_id"] == "IDEA-2026-004"
    assert selection["source_run"] == packet["source_run"]
    assert selection["source_artifact"] == packet["source_artifact"]
    assert selection["repository_approval_implied"] is False


def test_candidate_selection_does_not_imply_repository_approval():
    packet = build_candidate_review_packet(FINAL_COMPARISON)
    selection = record_human_candidate_selection(packet, selected_candidate_id="IDEA-2026-003", selected_by="operator")

    with pytest.raises(CandidatePromotionError, match="insufficient product context"):
        prepare_selected_candidate_bootstrap(packet, selection=selection)


def test_human_product_definition_artifact_separates_historical_evidence():
    definition = load_json(PRODUCT_DEFINITION)

    assert definition["historical_source_evidence"] == {
        "source_system": "idea-foundry",
        "source_track": "new-product-discovery",
        "source_run": "m3-final-2026-08-13-001",
        "source_artifact": "docs/m3-evaluation/m3-final-2026-08-13-001-comparison.json",
        "candidate_id": "IDEA-2026-003",
        "historical_title": "Recombined: Return Deadline Theater",
        "historical_evidence_conclusion": "prototype-worthy only",
    }
    assert definition["human_product_definition"]["provenance"] == "human-authored"
    assert definition["human_product_definition"]["candidate_id"] == "IDEA-2026-003"
    assert definition["human_selection"]["observed"] is True
    assert definition["human_selection"]["repository_approval_implied"] is False
    assert definition["repository_intent"]["owner"] == "kyamada1928"
    assert definition["repository_intent"]["repository"] == "return-deadline-theater"
    assert definition["repository_intent"]["local_path"] == "/Users/example/workplaces/return-deadline-theater"


def test_valid_human_product_definition_promotes_to_pending_repository_approval():
    packet = build_candidate_review_packet(FINAL_COMPARISON)
    selection = record_human_candidate_selection(
        packet,
        selected_candidate_id="IDEA-2026-003",
        selected_by="human-operator",
        selection_evidence_id="issue-80-human-selection",
    )
    definition = build_return_deadline_theater_product_definition()

    promoted = promote_human_defined_candidate(
        packet,
        selection=selection,
        product_definition=definition,
        common_handoff_work_item_id="M7-3A3-IDEA-2026-003-COMMON-HANDOFF",
        live_bootstrap_work_item_id="M7-3A3-IDEA-2026-003-BOOTSTRAP",
        trial_id="M7-3A3-IDEA-2026-003-TRIAL",
    )

    handoff = promoted["common_handoff"]
    plan = promoted["bootstrap_plan"]
    trial = promoted["live_trial"]
    assert handoff["request_type"] == "new-project"
    assert handoff["work_item_id"] == "M7-3A3-IDEA-2026-003-COMMON-HANDOFF"
    assert handoff["traceability"]["source_candidate_id"] == "IDEA-2026-003"
    assert handoff["traceability"]["source_run"] == "m3-final-2026-08-13-001"
    assert handoff["repository_intent"] == "kyamada1928/return-deadline-theater"
    assert handoff["objective"] == definition["human_product_definition"]["v1_objective"]
    assert plan["normalized_repository_name"] == "return-deadline-theater"
    assert plan["intended_local_path"] == "/Users/example/workplaces/return-deadline-theater"
    assert plan["agent_kit_config"]["policy_source"] == "trusted_bootstrapper_defaults"
    assert trial["current_state"] == "PENDING_HUMAN_REPOSITORY_APPROVAL"
    assert trial["human_product_definition_identity"] == "docs/m7-3a3-return-deadline-theater-product-definition.json"
    assert trial["human_candidate_selection_observed"] is True
    assert trial["repository_approval"] == "pending"
    assert trial["github_repository_identity"] is None
    assert trial["initial_issue_eligibility"]["eligible"] is False
    assert trial["observed_fleet_status"] == "not_observed / not_active"
    assert trial["safety"]["github_repository_created"] is False
    assert trial["safety"]["local_directory_created"] is False
    assert trial["safety"]["scaffold_written"] is False
    assert trial["safety"]["fleet_active_inferred"] is False


def test_collision_detection_remains_fail_closed_for_bootstrap_eligible_selection():
    packet = build_candidate_review_packet(FINAL_COMPARISON)
    selected = copy.deepcopy(packet["candidates"][0])
    selected.update(
        {
            "product_concept": "Source-backed concept",
            "problem_opportunity": "Source-backed problem",
            "proposed_product": "Source-backed product",
            "implementation_scope": ["Build the source-backed MVP"],
            "acceptance_criteria": ["Source-backed acceptance criterion"],
            "out_of_scope": ["Source-backed out-of-scope item"],
            "technical_risks": ["Source-backed technical risk"],
            "bootstrap_eligible": True,
            "repository_name_suggestion": "bad name",
        }
    )
    packet["candidates"] = [selected]
    selection = record_human_candidate_selection(packet, selected_candidate_id=selected["candidate_id"], selected_by="operator")

    with pytest.raises(CandidatePromotionError, match="repository name"):
        prepare_selected_candidate_bootstrap(packet, selection=selection)
