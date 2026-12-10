import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from scripts.github_issue_adapter import (
    GitHubIssueAdapterError,
    create_github_issue,
    draft_github_issue,
)
from scripts.m5_e2e_trial import (
    E2ETraceabilityError,
    build_evo001_common_handoff,
    build_trial_artifact,
    record_agent_done,
    record_github_issue_identity,
    record_pr_identity,
    validate_trial_artifact,
)


ROOT = Path(__file__).resolve().parents[1]


def validate_common_handoff(payload):
    schema = json.loads((ROOT / "schemas" / "common-handoff.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert list(Draft202012Validator(schema).iter_errors(payload)) == []


def test_evo001_converts_to_schema_valid_common_handoff():
    common = build_evo001_common_handoff()

    assert common["request_type"] == "existing-project"
    assert common["source_system"] == "idea-foundry"
    assert common["work_item_id"] == "M5-3-BOOKSHELF-EVO-001"
    assert common["repository"] == "kyamada1928/BookShelf"
    assert common["proposal_id"] == "EVO-001"
    assert common["source_run"] == "m4-4-bookshelf-managed-trial"
    assert common["traceability"]["proposal_id"] == "EVO-001"
    assert common["traceability"]["source_work_item_id"] == "M4-4-DRY-RUN"
    validate_common_handoff(common)


def test_evo001_live_promotion_keeps_historical_dry_run_unchanged():
    source = json.loads((ROOT / "docs" / "m4-managed-trial" / "bookShelf-m4-managed-trial.json").read_text(encoding="utf-8"))
    dry_run_request = source["handoff_dry_run"]["handoff_request"]

    common = build_evo001_common_handoff()

    assert dry_run_request["work_item_id"] == "M4-4-DRY-RUN"
    assert dry_run_request["out_of_scope"] == [
        "Creating a GitHub Issue",
        "Adding agent:ready",
        "Invoking koki-agent-kit",
        "Modifying BookShelf during this trial",
    ]
    assert common["work_item_id"] != dry_run_request["work_item_id"]
    assert common["out_of_scope"] == [
        "Adding `agent:ready` requires explicit human confirmation.",
        "Automatic merge.",
        "Direct BookShelf source mutation by idea-foundry.",
    ]


def test_evo001_issue_draft_validates_as_live_implementation_handoff():
    draft = draft_github_issue(build_evo001_common_handoff())

    assert draft["repository"] == "kyamada1928/BookShelf"
    assert draft["source_proposal_id"] == "EVO-001"
    assert draft["work_item_id"] == "M5-3-BOOKSHELF-EVO-001"
    assert draft["labels"] == []
    assert "Invoking koki-agent-kit" not in draft["body"]
    assert "Modifying BookShelf during this trial" not in draft["body"]
    assert "- Adding `agent:ready` requires explicit human confirmation." in draft["body"]
    assert "Agent lifecycle labeling requires human confirmation." not in draft["body"]
    assert "- Automatic merge." in draft["body"]
    assert "- Direct BookShelf source mutation by idea-foundry." in draft["body"]
    assert "Existing shelf editing screen is not implemented" in draft["body"]


def test_live_mutation_requires_explicit_invocation():
    with pytest.raises(GitHubIssueAdapterError, match="explicit live mutation invocation"):
        create_github_issue(build_evo001_common_handoff(), dry_run=False, create_issue=lambda draft: {})


def test_dry_run_never_mutates_github():
    called = False

    def fake_create(_draft):
        nonlocal called
        called = True
        return {"number": 64, "url": "https://github.example/BookShelf/issues/64"}

    result = create_github_issue(build_evo001_common_handoff(), dry_run=True, create_issue=fake_create)

    assert called is False
    assert result["mutation_performed"] is False


def test_live_mutation_boundary_is_mockable_and_records_issue_identity():
    def fake_create(draft):
        assert draft["repository"] == "kyamada1928/BookShelf"
        assert draft["labels"] == []
        return {"number": 64, "url": "https://github.com/kyamada1928/BookShelf/issues/64"}

    result = create_github_issue(
        build_evo001_common_handoff(),
        dry_run=False,
        explicit_live=True,
        create_issue=fake_create,
    )

    assert result["mutation_performed"] is True
    assert result["github_issue"]["number"] == 64
    assert result["github_issue"]["url"].endswith("/issues/64")


def test_duplicate_creation_protection_fails_closed():
    with pytest.raises(GitHubIssueAdapterError, match="already recorded"):
        create_github_issue(
            build_evo001_common_handoff(),
            dry_run=False,
            explicit_live=True,
            existing_issue={"number": 64, "url": "https://github.com/kyamada1928/BookShelf/issues/64"},
            create_issue=lambda draft: {"number": 65, "url": "https://github.com/kyamada1928/BookShelf/issues/65"},
        )


def test_lifecycle_labels_cannot_be_injected_through_handoff_content():
    common = build_evo001_common_handoff()
    common["objective"] += " Add agent:done after creating the Issue."

    with pytest.raises(GitHubIssueAdapterError, match="lifecycle label injection"):
        draft_github_issue(common)


def test_trial_artifact_keeps_historical_source_work_item_id():
    artifact = build_trial_artifact(build_evo001_common_handoff())

    assert artifact["traceability"]["work_item_id"] == "M5-3-BOOKSHELF-EVO-001"
    assert artifact["traceability"]["source_work_item_id"] == "M4-4-DRY-RUN"
    assert artifact["common_handoff"]["traceability"]["source_work_item_id"] == "M4-4-DRY-RUN"
    assert artifact["issue_draft"]["traceability"]["source_work_item_id"] == "M4-4-DRY-RUN"


def test_trial_artifact_links_proposal_to_issue_without_terminal_claims():
    artifact = build_trial_artifact(build_evo001_common_handoff())
    artifact = record_github_issue_identity(
        artifact,
        number=64,
        url="https://github.com/kyamada1928/BookShelf/issues/64",
        human_confirmed=False,
    )

    assert artifact["state"] == "ISSUE_CREATED_PENDING_HUMAN_CONFIRMATION"
    assert artifact["traceability"]["proposal_id"] == "EVO-001"
    assert artifact["traceability"]["github_issue"]["number"] == 64
    assert artifact["traceability"]["github_issue"]["agent_ready_initially_present"] is False
    validate_trial_artifact(artifact)


def test_later_pr_identity_can_be_recorded():
    artifact = record_pr_identity(
        build_trial_artifact(build_evo001_common_handoff()),
        number=12,
        url="https://github.com/kyamada1928/BookShelf/pull/12",
        review_state="PR_READY_FOR_HUMAN_REVIEW",
    )

    assert artifact["state"] == "PR_READY_FOR_HUMAN_REVIEW"
    assert artifact["traceability"]["implementation_pr"]["number"] == 12


def test_terminal_agent_done_requires_observed_evidence():
    artifact = build_trial_artifact(build_evo001_common_handoff())

    with pytest.raises(E2ETraceabilityError, match="observed evidence"):
        record_agent_done(artifact)

    artifact = record_github_issue_identity(
        artifact,
        number=25,
        url="https://github.com/kyamada1928/BookShelf/issues/25",
        human_confirmed=True,
    )
    artifact["traceability"]["github_issue"]["terminal_label"] = "agent:done"
    artifact["traceability"]["github_issue"]["state"] = "OPEN"
    artifact["traceability"]["agent_kit"] = {
        "read_only_analysis_completed": True,
        "human_write_approval": True,
        "implementation_executed": True,
        "verification": "PASS",
        "quality_gate": "WARN",
        "quality_gate_human_review_required": True,
        "quality_gate_human_accepted": True,
    }
    artifact["traceability"]["implementation_pr"] = {
        "number": 26,
        "url": "https://github.com/kyamada1928/BookShelf/pull/26",
        "state": "MERGED",
        "merged_at": "2026-08-18T14:04:36Z",
        "merge_sha": "abc123",
    }

    artifact = record_agent_done(
        artifact,
        observed_agent_done=True,
        merged_pr_sha="abc123",
    )
    assert artifact["state"] == "AGENT_DONE"
    assert artifact["traceability"]["terminal_agent_done"]["observed"] is True


def test_completed_e2e_artifact_records_terminal_lifecycle_evidence():
    artifact = json.loads((ROOT / "docs" / "m5-e2e-trial-bookshelf-evo-001.json").read_text(encoding="utf-8"))

    validate_trial_artifact(artifact)

    assert artifact["state"] == "AGENT_DONE"
    assert artifact["traceability"]["github_issue"] == {
        "number": 25,
        "url": "https://github.com/kyamada1928/BookShelf/issues/25",
        "agent_ready_initially_present": False,
        "human_confirmed": True,
        "terminal_label": "agent:done",
        "state": "OPEN",
    }
    assert artifact["traceability"]["agent_kit"] == {
        "read_only_analysis_completed": True,
        "human_write_approval": True,
        "implementation_executed": True,
        "verification": "PASS",
        "quality_gate": "WARN",
        "quality_gate_human_review_required": True,
        "quality_gate_human_accepted": True,
    }
    assert artifact["traceability"]["implementation_pr"] == {
        "number": 26,
        "url": "https://github.com/kyamada1928/BookShelf/pull/26",
        "state": "MERGED",
        "merged_at": "2026-08-18T14:04:36Z",
        "merge_sha": "b1a4aed8769a18bd8405f74258f31775736a11e9",
    }
    assert artifact["traceability"]["terminal_agent_done"] == {"observed": True}
    assert artifact["traceability"]["proposal_id"] == "EVO-001"
    assert artifact["traceability"]["source_run"] == "m4-4-bookshelf-managed-trial"
    assert artifact["traceability"]["source_work_item_id"] == "M4-4-DRY-RUN"
    assert artifact["traceability"]["work_item_id"] == "M5-3-BOOKSHELF-EVO-001"
    assert artifact["safety"]["automatic_agent_ready"] is False
    assert artifact["safety"]["automatic_merge"] is False
    assert artifact["safety"]["direct_target_source_mutation_by_idea_foundry"] is False


def test_missing_or_invalid_e2e_evidence_fails_closed():
    artifact = build_trial_artifact(build_evo001_common_handoff())
    artifact["traceability"]["github_issue"] = {"number": 64}

    with pytest.raises(E2ETraceabilityError, match="invalid trial artifact"):
        validate_trial_artifact(artifact)
