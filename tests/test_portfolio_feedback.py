import copy
import json
from pathlib import Path

import pytest

from scripts.portfolio_feedback import (
    FeedbackError,
    append_outcome,
    build_existing_product_learning_context,
    build_new_product_learning_context,
    derive_portfolio_knowledge,
    ingest_m5_bookshelf_outcome,
    ingest_m7_return_deadline_outcome,
    ingest_production_v1_run_outcomes,
    ingest_m8_decision_outcomes,
    ingest_outcome_record,
    replay_historical_feedback,
    validate_portfolio_knowledge,
)


ROOT = Path(__file__).resolve().parents[1]


def load_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def test_ingests_valid_existing_project_agent_done_outcome():
    outcome = ingest_m5_bookshelf_outcome(ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json")

    assert outcome["outcome_id"] == "m9:existing-project:M5-3-BOOKSHELF-EVO-001"
    assert outcome["request_type"] == "existing-project"
    assert outcome["work_item_id"] == "M5-3-BOOKSHELF-EVO-001"
    assert outcome["proposal_id"] == "EVO-001"
    assert outcome["repository"] == "kyamada1928/BookShelf"
    assert outcome["github_issue"]["number"] == 25
    assert outcome["pull_request"]["number"] == 26
    assert outcome["agent_done"]["observed"] is True
    assert "implementation_terminal_agent_done" in outcome["signals"]


def test_ingests_valid_new_project_agent_done_outcome():
    outcome = ingest_m7_return_deadline_outcome(ROOT / "docs/m7-final-closeout-return-deadline-theater.json")

    assert outcome["outcome_id"] == "m9:new-project:M7-FINAL-RETURN-DEADLINE-THEATER"
    assert outcome["request_type"] == "new-project"
    assert outcome["product_id"] == "IDEA-2026-003"
    assert outcome["candidate_id"] == "IDEA-2026-003"
    assert outcome["repository"] == "kyamada1928/return-deadline-theater"
    assert outcome["github_issue"]["number"] == 2
    assert outcome["pull_request"]["number"] == 3
    assert outcome["pull_request"]["merge_sha"] == "cb57630"
    assert outcome["agent_done"]["observed"] is True


def test_issue_pr_and_source_work_item_linkage():
    outcome = ingest_m5_bookshelf_outcome(ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json")

    assert outcome["traceability"]["source_work_item_id"] == "M4-4-DRY-RUN"
    assert outcome["traceability"]["work_item_id"] == "M5-3-BOOKSHELF-EVO-001"
    assert outcome["traceability"]["github_issue_number"] == 25
    assert outcome["traceability"]["pull_request_number"] == 26


def test_candidate_and_proposal_linkage():
    existing = ingest_m5_bookshelf_outcome(ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json")
    new = ingest_m7_return_deadline_outcome(ROOT / "docs/m7-final-closeout-return-deadline-theater.json")

    assert existing["proposal_id"] == "EVO-001"
    assert existing["candidate_id"] is None
    assert new["candidate_id"] == "IDEA-2026-003"
    assert new["proposal_id"] is None


def test_merged_and_accepted_signals_are_distinct():
    outcome = ingest_m5_bookshelf_outcome(ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json")

    assert "improvement_selected" in outcome["signals"]
    assert "pull_request_merged" in outcome["signals"]
    assert outcome["signals"]["improvement_selected"]["meaning"] != outcome["signals"]["pull_request_merged"]["meaning"]


def test_not_selected_signal_for_unselected_m4_proposals():
    outcomes = replay_historical_feedback(ROOT)
    not_selected = [item for item in outcomes if item["signals"].get("improvement_not_selected")]

    assert {item["proposal_id"] for item in not_selected} == {"EVO-002", "EVO-003", "EVO-004"}
    assert all(item["lifecycle_state"] == "decision_only" for item in not_selected)
    assert all("improvement_rejected" not in item["signals"] for item in not_selected)
    assert all("improvement_explicitly_rejected" not in item["signals"] for item in not_selected)


def test_missing_optional_evidence_uses_null_not_fabrication():
    payload = load_json("docs/m5-e2e-trial-bookshelf-evo-001.json")
    payload["traceability"]["implementation_pr"].pop("merge_sha")

    outcome = ingest_outcome_record(payload, source_ref="memory:m5")

    assert outcome["pull_request"]["merge_sha"] is None
    assert "pull_request_merged" in outcome["signals"]


def test_malformed_and_unknown_source_fail_closed():
    with pytest.raises(FeedbackError, match="outcome evidence must be an object"):
        ingest_outcome_record([], source_ref="bad")
    with pytest.raises(FeedbackError, match="unknown outcome evidence source"):
        ingest_outcome_record({"schema_version": 1, "state": "UNKNOWN"}, source_ref="bad")


def test_identical_replay_idempotent_and_conflicting_replay_fails_closed():
    outcome = ingest_m5_bookshelf_outcome(ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json")
    first = append_outcome([], outcome)
    second = append_outcome(first["outcomes"], copy.deepcopy(outcome))

    assert second["status"] == "replayed"
    assert len(second["outcomes"]) == 1

    conflict = copy.deepcopy(outcome)
    conflict["pull_request"]["number"] = 999
    with pytest.raises(FeedbackError, match="conflicting outcome replay"):
        append_outcome(first["outcomes"], conflict)


def test_contradictory_terminal_state_fails_closed():
    outcome = ingest_m5_bookshelf_outcome(ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json")
    contradiction = copy.deepcopy(outcome)
    contradiction["pull_request"]["state"] = "CLOSED"

    with pytest.raises(FeedbackError, match="contradictory terminal state"):
        append_outcome([outcome], contradiction)


def test_normalized_outcome_preserves_provenance_and_source_refs():
    outcome = ingest_m7_return_deadline_outcome(ROOT / "docs/m7-final-closeout-return-deadline-theater.json")

    assert outcome["provenance"]["source_artifact"] == "docs/m7-final-closeout-return-deadline-theater.json"
    assert "source_evidence_refs" in outcome
    assert "docs/m7-3a3-return-deadline-theater-common-handoff.json" in outcome["source_evidence_refs"]


def test_raw_historical_evidence_remains_unchanged():
    path = ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json"
    before = path.read_text(encoding="utf-8")

    replay_historical_feedback(ROOT)

    assert path.read_text(encoding="utf-8") == before


def test_knowledge_derivation_and_idempotency():
    outcomes = replay_historical_feedback(ROOT)
    first = derive_portfolio_knowledge(outcomes)
    second = derive_portfolio_knowledge(copy.deepcopy(outcomes))

    assert first == second
    assert first["schema_version"] == 1
    assert len(first["outcome_ids"]) >= 2


def test_portfolio_representation_for_multiple_products():
    knowledge = derive_portfolio_knowledge(replay_historical_feedback(ROOT))

    assert "bookshelf" in knowledge["products"]
    assert "IDEA-2026-003" in knowledge["products"]
    assert knowledge["products"]["bookshelf"]["implemented_improvements"][0]["proposal_id"] == "EVO-001"
    assert knowledge["products"]["IDEA-2026-003"]["implemented_candidates"][0]["candidate_id"] == "IDEA-2026-003"


def test_future_new_product_learning_context():
    knowledge = derive_portfolio_knowledge(replay_historical_feedback(ROOT))
    context = build_new_product_learning_context(knowledge)

    assert context["read_only"] is True
    assert context["implemented_candidates"][0]["candidate_id"] == "IDEA-2026-003"
    assert context["authority"]["implementation_write_approved"] is False
    assert "provenance" in context["implemented_candidates"][0]


def test_future_existing_product_learning_context():
    knowledge = derive_portfolio_knowledge(replay_historical_feedback(ROOT))
    context = build_existing_product_learning_context(knowledge, repository="kyamada1928/BookShelf")

    assert context["repository"] == "kyamada1928/BookShelf"
    assert context["implemented_improvements"][0]["proposal_id"] == "EVO-001"
    assert {item["proposal_id"] for item in context["not_selected_improvements"]} == {"EVO-002", "EVO-003", "EVO-004"}
    assert context["explicitly_rejected_improvements"] == []
    assert context["authority"]["agent_ready_allowed"] is False


def test_complete_production_v1_run_is_canonical_existing_product_outcome(tmp_path):
    from tests.test_production_v1_supervisor import _completed_run_004_evidence, _seed_feedback_docs, _write_state

    _seed_feedback_docs(tmp_path)
    _write_state(tmp_path / "docs" / "production-v1-run-004-state.json", _completed_run_004_evidence())
    outcomes = ingest_production_v1_run_outcomes(tmp_path)
    run_004 = [item for item in outcomes if item["work_item_id"] == "PV1-004-BOOKSHELF-EVO-008"]

    assert len(run_004) == 1
    assert run_004[0]["proposal_id"] == "PV1-EVO-008"
    assert run_004[0]["traceability"]["source_proposal_id"] == "EVO-004"
    assert run_004[0]["signals"]["implementation_terminal_agent_done"]["value"] is True

    knowledge = derive_portfolio_knowledge(replay_historical_feedback(tmp_path))
    context = build_existing_product_learning_context(knowledge, repository="kyamada1928/BookShelf")
    implemented = {item["proposal_id"] for item in context["implemented_improvements"]}

    assert "PV1-EVO-008" in implemented


def test_empty_and_malformed_knowledge_behavior():
    empty_new = build_new_product_learning_context(validate_portfolio_knowledge({"schema_version": 1, "products": {}, "outcome_ids": []}))
    assert empty_new["implemented_candidates"] == []

    with pytest.raises(FeedbackError, match="portfolio knowledge must be an object"):
        validate_portfolio_knowledge([])
    with pytest.raises(FeedbackError, match="portfolio knowledge products are missing"):
        validate_portfolio_knowledge({"schema_version": 1})


def test_learning_context_cannot_grant_authority_or_override_policy():
    knowledge = derive_portfolio_knowledge(replay_historical_feedback(ROOT))
    knowledge["sandbox"] = "danger-full-access"
    knowledge["agent_ready_allowed"] = True

    context = build_new_product_learning_context(knowledge)

    assert context["authority"]["implementation_write_approved"] is False
    assert context["authority"]["agent_ready_allowed"] is False
    assert "sandbox" not in json.dumps(context)


def test_generated_artifacts_contain_no_secrets():
    knowledge = derive_portfolio_knowledge(replay_historical_feedback(ROOT))
    rendered = json.dumps(knowledge, sort_keys=True)

    assert "OPENAI_API_KEY" not in rendered
    assert "sk-" not in rendered
