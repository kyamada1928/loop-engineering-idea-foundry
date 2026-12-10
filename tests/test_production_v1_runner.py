import json
import shutil
from pathlib import Path

import pytest

from scripts.production_v1_runner import (
    ProductionV1Error,
    advance_run,
    approval_reduction_analysis,
    create_run,
    historical_replay,
    load_state,
    save_state,
    touchpoint_metrics,
)


ROOT = Path(__file__).resolve().parents[1]


def test_existing_project_full_state_progression():
    run = create_run(
        run_id="pv1-existing-001",
        run_type="existing-project",
        work_item_id="M5-3-BOOKSHELF-EVO-001",
        repository="kyamada1928/BookShelf",
        proposal_id="EVO-001",
    )
    run = advance_run(run)
    assert run["state"] == "WAITING_PRODUCT_DECISION"

    run = advance_run(run, decisions={"product": "selected"})
    assert run["state"] == "WAITING_FLEET_ACTIVE"

    run = advance_run(run, observations={"fleet_status": "ACTIVE"})
    assert run["state"] == "WAITING_AGENT_READY_CONFIRMATION"

    run = advance_run(run, decisions={"agent_ready": "approved"})
    assert run["state"] == "AGENT_READY"

    run = advance_run(run, observations={"implementation_running": True, "write_approval": "approved"})
    assert run["state"] == "IMPLEMENTATION_RUNNING"

    run = advance_run(run, observations={"pull_request": {"number": 26, "state": "OPEN"}})
    assert run["state"] == "WAITING_FINAL_MERGE"

    run = advance_run(run, decisions={"final_merge": "approved"}, observations={"pull_request": {"number": 26, "state": "MERGED"}, "agent_done": True})
    assert run["state"] == "COMPLETE"
    assert "FEEDBACK_INGESTED" in [step["to"] for step in run["transitions"]]


def test_new_project_full_state_progression():
    run = create_run(
        run_id="pv1-new-001",
        run_type="new-project",
        work_item_id="M7-3A3-IDEA-2026-003-COMMON-HANDOFF",
        repository="kyamada1928/return-deadline-theater",
        candidate_id="IDEA-2026-003",
        product_id="IDEA-2026-003",
        product_definition_required=True,
    )

    run = advance_run(run, decisions={"product": "selected"})
    assert run["state"] == "WAITING_PRODUCT_DEFINITION"

    run = advance_run(run, decisions={"product_definition": "provided"})
    assert run["state"] == "WAITING_REPOSITORY_APPROVAL"

    run = advance_run(run, decisions={"repository_creation": "approved"})
    assert run["state"] == "WAITING_FLEET_ACTIVE"

    run = advance_run(
        run,
        decisions={"agent_ready": "approved", "final_merge": "approved"},
        observations={
            "fleet_status": "ACTIVE",
            "implementation_running": True,
            "write_approval": "approved",
            "pull_request": {"number": 3, "state": "MERGED", "merge_sha": "cb57630"},
            "agent_done": True,
        },
    )

    assert run["state"] == "COMPLETE"
    assert run["external_identities"]["repository"] == "kyamada1928/return-deadline-theater"


def test_required_human_gates_stop_progression():
    run = create_run(run_id="pv1-gate-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")

    waiting = advance_run(run)

    assert waiting["state"] == "WAITING_PRODUCT_DECISION"
    assert waiting["pending_gate"]["gate"] == "product_selection"


def test_safe_automatic_transitions():
    run = create_run(run_id="pv1-auto-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected"})

    assert "HANDOFF_READY" in [step["to"] for step in run["transitions"]]
    assert "ISSUE_DRAFT_READY" not in [step["to"] for step in run["transitions"]]


def test_repository_approval_new_project_only():
    existing = create_run(run_id="pv1-existing-no-repo-gate", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    new = create_run(run_id="pv1-new-repo-gate", run_type="new-project", work_item_id="WORK-2", repository="owner/new", candidate_id="IDEA-1")

    assert advance_run(existing, decisions={"product": "selected"})["state"] == "WAITING_FLEET_ACTIVE"
    assert advance_run(new, decisions={"product": "selected"})["state"] == "WAITING_REPOSITORY_APPROVAL"


def test_fleet_active_requirement():
    run = create_run(run_id="pv1-fleet-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "DISCOVERED"})

    assert run["state"] == "WAITING_FLEET_ACTIVE"
    assert run["pending_gate"]["gate"] == "fleet_active"


def test_agent_ready_requirement():
    run = create_run(run_id="pv1-agent-ready-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})

    assert run["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert run["pending_gate"]["gate"] == "agent_ready_confirmation"
    assert run["pending_gate"]["interface"] == "Telegram inline button"
    assert run["pending_gate"]["required_action"] == "Review Issue draft and explicitly authorize Issue creation + agent:ready"


def test_implementation_running_observation():
    run = create_run(run_id="pv1-impl-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE"})

    assert run["state"] == "AGENT_READY"
    assert run["pending_gate"]["gate"] == "agent_kit_pickup"
    assert run["last_observed_external_state"]["implementation_running"] is None


def _handed_off_run(labels, run_id="pv1-handoff-001"):
    run = create_run(run_id=run_id, run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    return advance_run(
        run,
        decisions={"product": "selected", "agent_ready": "approved"},
        observations={"fleet_status": "ACTIVE", "github_issue": {"number": 7, "state": "OPEN", "labels": labels}},
    )


def test_agent_ready_label_alone_is_not_implementation_running():
    run = _handed_off_run(["agent:ready"])

    assert run["state"] == "AGENT_READY"
    assert "IMPLEMENTATION_RUNNING" not in run["completed_transitions"]
    assert run["pending_gate"]["gate"] == "agent_kit_pickup"
    assert run["pending_gate"]["required_action"] == "Wait for koki-agent-kit to claim Issue #7"


@pytest.mark.parametrize("label", ["agent:running", "agent:analyzed", "agent:write-approved", "agent:implementing"])
def test_kit_execution_label_moves_agent_ready_to_implementation_running(label):
    run = _handed_off_run(["agent:ready"])
    run = advance_run(run, observations={"github_issue": {"number": 7, "state": "OPEN", "labels": [label]}})

    assert run["state"] == "IMPLEMENTATION_RUNNING"
    assert run["pending_gate"] is None


def test_stale_implementation_flag_does_not_override_issue_labels():
    run = _handed_off_run(["agent:ready"])
    run = advance_run(run, observations={"implementation_running": True, "github_issue": {"number": 7, "state": "OPEN", "labels": ["agent:ready"]}})

    assert run["state"] == "AGENT_READY"


@pytest.mark.parametrize("label", ["agent:blocked", "agent:failed"])
def test_kit_stop_before_execution_moves_to_agent_blocked(label):
    run = _handed_off_run([label])

    assert run["state"] == "AGENT_BLOCKED"
    assert "IMPLEMENTATION_RUNNING" not in run["completed_transitions"]
    assert run["pending_gate"]["gate"] == "agent_kit_recovery"
    assert label in run["pending_gate"]["required_action"]
    assert run["block_reason"] is None


def test_kit_stop_during_implementation_running_moves_to_agent_blocked():
    run = _handed_off_run(["agent:running"])
    assert run["state"] == "IMPLEMENTATION_RUNNING"

    run = advance_run(run, observations={"github_issue": {"number": 7, "state": "OPEN", "labels": ["agent:blocked"]}})

    assert run["state"] == "AGENT_BLOCKED"
    assert run["transitions"][-1]["from"] == "IMPLEMENTATION_RUNNING"
    assert run["pending_gate"]["gate"] == "agent_kit_recovery"


def test_agent_blocked_waits_then_resumes_after_kit_recovery():
    run = _handed_off_run(["agent:blocked"])
    still_blocked = advance_run(run, observations={"github_issue": {"number": 7, "state": "OPEN", "labels": ["agent:blocked"]}})
    assert still_blocked["state"] == "AGENT_BLOCKED"
    assert still_blocked["transitions"] == run["transitions"]

    retried = advance_run(still_blocked, observations={"github_issue": {"number": 7, "state": "OPEN", "labels": ["agent:ready"]}})
    assert retried["state"] == "AGENT_READY"
    assert retried["pending_gate"]["gate"] == "agent_kit_pickup"

    running = advance_run(retried, observations={"github_issue": {"number": 7, "state": "OPEN", "labels": ["agent:running"]}})
    assert running["state"] == "IMPLEMENTATION_RUNNING"
    assert [step["to"] for step in running["transitions"][-3:]] == ["AGENT_BLOCKED", "AGENT_READY", "IMPLEMENTATION_RUNNING"]
    assert running["human_decisions"]["agent_ready"] == "approved"


def test_open_pr_moves_implementation_running_to_merge_gate():
    run = _handed_off_run(["agent:running"])
    run = advance_run(
        run,
        observations={"github_issue": {"number": 7, "state": "OPEN", "labels": ["agent:pr-open"]}, "pull_request": {"number": 8, "state": "OPEN"}},
    )

    assert run["state"] == "WAITING_FINAL_MERGE"


def test_pr_ready_merge_and_agent_done_observation():
    run = create_run(run_id="pv1-pr-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE"})
    run = advance_run(run, observations={"pull_request": {"number": 10, "state": "OPEN"}})

    assert run["state"] == "WAITING_FINAL_MERGE"

    run = advance_run(run, decisions={"final_merge": "approved"}, observations={"pull_request": {"number": 10, "state": "MERGED"}, "agent_done": True})

    assert run["state"] == "COMPLETE"
    assert run["last_observed_external_state"]["agent_done"] is True


def _waiting_final_merge_run(*, run_id="pv1-oob-merge-001", pr_number=42):
    run = create_run(
        run_id=run_id,
        run_type="existing-project",
        work_item_id="PV1-009-BOOKSHELF-EVO-013",
        repository="kyamada1928/BookShelf",
        proposal_id="PV1-EVO-013",
    )
    run = advance_run(
        run,
        decisions={"product": "selected", "agent_ready": "approved"},
        observations={"fleet_status": "ACTIVE"},
    )
    run = advance_run(
        run,
        observations={
            "write_approval": "approved",
            "implementation_running": True,
            "pull_request": {"number": pr_number, "state": "OPEN", "merge_sha": None},
        },
    )
    assert run["state"] == "WAITING_FINAL_MERGE"
    assert run["human_decisions"].get("final_merge") is None
    return run


def test_waiting_final_merge_exact_merged_pr_without_telegram_approval():
    run = _waiting_final_merge_run()

    run = advance_run(
        run,
        observations={
            "pull_request": {
                "number": 42,
                "state": "MERGED",
                "merge_sha": "cafebabe",
                "merged_at": "2026-09-05T13:20:46Z",
            },
            "agent_done": True,
        },
    )

    assert run["state"] == "COMPLETE"
    assert run["human_decisions"].get("final_merge") is None
    assert run["external_recovery"]["final_merge"] == {
        "kind": "out_of_band_github_merge",
        "pr_number": 42,
        "merge_sha": "cafebabe",
        "merged_at": "2026-09-05T13:20:46Z",
        "telegram_merge_approval_observed": False,
    }
    merge_gate = next(item for item in run["human_touchpoints"] if item["gate"] == "final_merge_approval")
    assert merge_gate["decision"] is None
    assert merge_gate["interface"] == "Telegram inline button"
    recovery = next(item for item in run["human_touchpoints"] if item["gate"] == "out_of_band_github_merge")
    assert recovery["decision"] == "externally_merged"
    assert recovery["interface"] == "GitHub manual action"


def test_waiting_final_merge_out_of_band_merge_restart_is_idempotent():
    run = _waiting_final_merge_run()
    first = advance_run(
        run,
        observations={"pull_request": {"number": 42, "state": "MERGED", "merge_sha": "cafebabe"}, "agent_done": True},
    )
    second = advance_run(first)

    assert second["state"] == first["state"] == "COMPLETE"
    assert len(second["transitions"]) == len(first["transitions"])
    assert [item for item in second["human_touchpoints"] if item["gate"] == "out_of_band_github_merge"] == [
        item for item in first["human_touchpoints"] if item["gate"] == "out_of_band_github_merge"
    ]
    assert second["human_decisions"].get("final_merge") is None


def test_waiting_final_merge_unrelated_pr_does_not_reconcile():
    run = _waiting_final_merge_run()

    with pytest.raises(ProductionV1Error, match="conflicting PR identity"):
        advance_run(
            run,
            observations={"pull_request": {"number": 99, "state": "MERGED", "merge_sha": "latest"}, "agent_done": True},
        )

    assert run["state"] == "WAITING_FINAL_MERGE"
    assert run["human_decisions"].get("final_merge") is None
    assert run["last_observed_external_state"]["pull_request"]["state"] == "OPEN"


def test_blocked_state_for_rejected_product_decision():
    run = create_run(run_id="pv1-blocked-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "rejected"})

    assert run["state"] == "BLOCKED"
    assert "rejected" in run["block_reason"]


def test_pre_implementation_duplicate_blocks_without_complete_or_issue():
    run = create_run(run_id="pv1-dup-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})

    assert run["state"] == "WAITING_AGENT_READY_CONFIRMATION"

    blocked = advance_run(run, decisions={"pre_implementation_review": "duplicate"})

    assert blocked["state"] == "BLOCKED"
    assert blocked["state"] != "COMPLETE"
    assert blocked["human_decisions"]["product"] == "selected"
    assert blocked["human_decisions"]["pre_implementation_review"] == "duplicate"
    assert "agent_ready" not in blocked["human_decisions"]
    assert "duplicate" in blocked["block_reason"]
    assert blocked["authority"]["github_issue_auto_created"] is False
    assert blocked["authority"]["agent_ready_auto_added"] is False


def test_pre_implementation_duplicate_fails_closed_after_issue_or_agent_ready():
    run = create_run(run_id="pv1-dup-002", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    waiting = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})

    with pytest.raises(ProductionV1Error, match="GitHub Issue"):
        advance_run(
            waiting,
            decisions={"pre_implementation_review": "duplicate"},
            observations={"github_issue": {"number": 99, "state": "OPEN"}},
        )

    ready = advance_run(waiting, decisions={"agent_ready": "approved"})
    with pytest.raises(ProductionV1Error, match="agent:ready"):
        advance_run(ready, decisions={"pre_implementation_review": "duplicate"})


def test_resume_after_interruption(tmp_path):
    path = tmp_path / "state.json"
    run = create_run(run_id="pv1-resume-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    waiting = advance_run(run)
    save_state(waiting, path)

    resumed = load_state(path)
    advanced = advance_run(resumed, decisions={"product": "selected"})

    assert advanced["run_id"] == "pv1-resume-001"
    assert advanced["state"] == "WAITING_FLEET_ACTIVE"


def test_repeated_resume_idempotency():
    run = create_run(run_id="pv1-idem-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    first = advance_run(run, decisions={"product": "selected"})
    second = advance_run(first, decisions={"product": "selected"})

    assert second["state"] == first["state"]
    assert len(second["touchpoints"]) == len(first["touchpoints"])


def test_duplicate_external_event_handling():
    run = create_run(run_id="pv1-dup-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE"})
    first = advance_run(run, observations={"pull_request": {"number": 10, "state": "OPEN"}})
    second = advance_run(first, observations={"pull_request": {"number": 10, "state": "OPEN"}})

    assert second["state"] == first["state"]
    assert second["external_identities"]["pull_request_number"] == 10


def test_conflicting_issue_identity_fails_closed():
    run = create_run(run_id="pv1-issue-conflict", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE", "github_issue": {"number": 1}})

    with pytest.raises(ProductionV1Error, match="conflicting issue identity"):
        advance_run(run, observations={"github_issue": {"number": 2}})


def test_conflicting_pr_identity_fails_closed():
    run = create_run(run_id="pv1-pr-conflict", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE", "pull_request": {"number": 1, "state": "OPEN"}})

    with pytest.raises(ProductionV1Error, match="conflicting PR identity"):
        advance_run(run, observations={"pull_request": {"number": 2, "state": "OPEN"}})


def test_malformed_persisted_state_fails_closed(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"schema_version": 1, "state": "NOPE"}), encoding="utf-8")

    with pytest.raises(ProductionV1Error, match="malformed production state"):
        load_state(path)


def test_human_touchpoint_recording_and_metrics():
    run = create_run(run_id="pv1-touch-001", run_type="new-project", work_item_id="WORK-1", repository="owner/new", candidate_id="IDEA-1")
    run = advance_run(run)
    run = advance_run(run, decisions={"product": "selected"})
    run = advance_run(run, decisions={"repository_creation": "approved"})
    metrics = touchpoint_metrics(run)

    assert metrics["total_human_touchpoints"] == 2
    assert metrics["normal_path_approvals"] == 2
    assert metrics["telegram_button_clicks"] == 2


def _replay_root(tmp_path):
    """Replays write M9 artifacts under root/docs, so they run against a copy of the evidence."""
    shutil.copytree(ROOT / "docs", tmp_path / "docs")
    return tmp_path


def test_historical_bookshelf_replay_reaches_complete(tmp_path):
    replay = historical_replay(_replay_root(tmp_path), "bookshelf-evo-001")

    assert replay["state"] == "COMPLETE"
    assert replay["external_identities"]["github_issue_number"] == 25
    assert replay["external_identities"]["pull_request_number"] == 26


def test_historical_return_deadline_replay_reaches_complete(tmp_path):
    replay = historical_replay(_replay_root(tmp_path), "return-deadline-theater")

    assert replay["state"] == "COMPLETE"
    assert replay["external_identities"]["pull_request_number"] == 3
    assert replay["external_identities"]["merge_sha"] == "cb57630"


def test_no_implementation_authority_escalation():
    run = create_run(run_id="pv1-auth-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    run = advance_run(run, decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE"})

    assert run["authority"]["implementation_write_approved"] is False
    assert run["authority"]["fleet_self_authorized"] is False
    assert run["authority"]["auto_merge_allowed"] is False


def test_no_target_repository_mutation_or_secret_leakage():
    run = create_run(run_id="pv1-secret-001", run_type="existing-project", work_item_id="WORK-1", repository="owner/repo", proposal_id="EVO-1")
    rendered = json.dumps(advance_run(run), sort_keys=True)

    assert "OPENAI_API_KEY" not in rendered
    assert "sk-" not in rendered
    assert "target_repository_mutated" not in rendered


def test_approval_reduction_analysis_classifies_current_gates():
    analysis = approval_reduction_analysis()

    assert analysis["candidate_or_improvement_selection"]["classification"] == "MUST_REMAIN_HUMAN"
    assert analysis["repository_creation_approval"]["classification"] == "NEEDS_MORE_EVIDENCE"
    assert analysis["agent_ready_confirmation"]["classification"] == "SAFE_TO_CONSOLIDATE"
    assert analysis["koki_agent_kit_write_approval"]["classification"] == "NEEDS_MORE_EVIDENCE"
    assert analysis["final_merge_approval"]["classification"] == "MUST_REMAIN_HUMAN"
