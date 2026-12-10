"""A run recreated under a deterministic run id must not reuse its earlier instance's decisions."""

import json

import pytest

from scripts.completion_feedback_bridge import earlier_feedback_decision, load_consumption_ledger, run_completion_feedback_bridge
from scripts.production_v1_issue_ready import IssueReadyError, execute_authorized_issue_ready
from scripts.production_v1_runner import advance_run, create_run
from scripts.production_v1_supervisor import (
    EARLIER_RUN_INSTANCE_DECISIONS,
    SupervisorError,
    _load_observations,
    _separate_earlier_run_instance_decisions,
    supervise_once,
)
from tests.test_completion_feedback_bridge import _observation


RUN_ID = "cfb-IDEA-TEST-001-i1"
WORK_ITEM = "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF-NEXT-AC1-Discovery"
PROPOSAL = "NEXT-IDEA-TEST-001-AC1 Discovery-1"
REPOSITORY = "kyamada1928/ExampleProduct"


def _write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _recreated_run(created_at="2026-10-02T04:22:00Z"):
    run = advance_run(
        create_run(
            run_id=RUN_ID,
            run_type="existing-project",
            work_item_id=WORK_ITEM,
            repository=REPOSITORY,
            product_id="IDEA-TEST-001",
            proposal_id=PROPOSAL,
        )
    )
    run["created_at"] = created_at
    run["pending_decision_context"] = {"decision_id": "DEC-CFB-IDEA-TEST-001-1-AC1-Discovery", "source_run": RUN_ID}
    return run


def _issue_ready_decision(observed_at, result="ready"):
    return {
        "decision_id": f"DEC-PV1-ISSUE-READY-{RUN_ID}",
        "decision_type": "agent_ready_confirmation",
        "run_id": RUN_ID,
        "source_run": RUN_ID,
        "work_item_id": WORK_ITEM,
        "proposal_id": PROPOSAL,
        "repository": REPOSITORY,
        "result": result,
        "observed_at": observed_at,
    }


def _observations(tmp_path, run, issue_ready_decisions):
    return _load_observations(
        _write_json(tmp_path / "observations.json", {"fleet_status": "ACTIVE"}),
        run=run,
        decision_log_path=_write_json(tmp_path / "m8-log.json", []),
        issue_ready_log_path=_write_json(tmp_path / "issue-ready-log.json", issue_ready_decisions),
        github_issue_loader=lambda _run: {},
        agent_kit_loader=lambda _run: {},
    )


def _refuse(*_args, **_kwargs):
    raise AssertionError("GitHub must not be mutated for a recreated run")


def test_issue_ready_approval_from_earlier_run_instance_blocks_recreated_run(tmp_path):
    run = _recreated_run()
    observations = _observations(tmp_path, run, [_issue_ready_decision("2026-09-23T15:18:20Z")])

    assert observations["issue_ready_decisions"] == []
    assert [item["decision_id"] for item in observations[EARLIER_RUN_INSTANCE_DECISIONS]] == [f"DEC-PV1-ISSUE-READY-{RUN_ID}"]

    result = supervise_once(run, observations, root=tmp_path, create_issue=_refuse, add_issue_label=_refuse)

    assert result["run"]["state"] == "BLOCKED"
    assert "run id reused" in result["run"]["block_reason"]
    assert f"DEC-PV1-ISSUE-READY-{RUN_ID}" in result["run"]["block_reason"]
    assert result["trusted_event"]["kind"] == "run_identity_reused"
    assert result["run"]["external_identities"].get("github_issue_number") is None


def test_issue_ready_approval_after_run_creation_still_applies():
    run = _recreated_run()
    decision = _issue_ready_decision("2026-10-02T05:00:00Z")
    observations = _separate_earlier_run_instance_decisions({"issue_ready_decisions": [decision]}, run)
    assert observations["issue_ready_decisions"] == [decision]
    assert EARLIER_RUN_INSTANCE_DECISIONS not in observations


def test_runs_without_created_at_keep_existing_decision_matching():
    run = _recreated_run()
    run.pop("created_at")
    decision = _issue_ready_decision("2026-09-23T15:18:20Z")
    observations = _separate_earlier_run_instance_decisions({"issue_ready_decisions": [decision]}, run)
    assert observations["issue_ready_decisions"] == [decision]


def test_earlier_rejection_does_not_block_recreated_run(tmp_path):
    run = _recreated_run()
    observations = _observations(tmp_path, run, [_issue_ready_decision("2026-09-23T15:18:20Z", result="rejected")])
    result = supervise_once(run, observations, root=tmp_path, create_issue=_refuse, add_issue_label=_refuse)
    assert result["run"]["state"] == "WAITING_PRODUCT_DECISION"


def test_issue_ready_execution_failure_is_a_supervisor_error_not_a_crash(tmp_path):
    run = _recreated_run(created_at="2026-09-01T00:00:00Z")
    observations = {"issue_ready_decisions": [_issue_ready_decision("2026-09-23T15:18:20Z")], "fleet_status": "ACTIVE"}
    with pytest.raises(SupervisorError, match="issue-ready execution failed"):
        supervise_once(run, observations, root=tmp_path, create_issue=_refuse, add_issue_label=_refuse)


def test_issue_ready_does_not_reapply_agent_ready_to_a_done_issue(tmp_path):
    run = _recreated_run()
    approval = _issue_ready_decision("2026-10-02T05:00:00Z")
    done_issue = {"number": 3, "work_item_id": WORK_ITEM, "proposal_id": PROPOSAL, "repository": REPOSITORY, "labels": ["agent:done"]}
    with pytest.raises(IssueReadyError, match="already done in Issue #3"):
        execute_authorized_issue_ready(
            run,
            approval,
            root=tmp_path,
            create_issue=_refuse,
            add_issue_label=_refuse,
            observed_issues=[done_issue],
        )


def test_earlier_feedback_decision_reads_issue_ready_and_product_logs(tmp_path):
    assert earlier_feedback_decision(tmp_path, RUN_ID) is None
    _write_json(tmp_path / "m8-telegram-product-decisions-log.json", [
        {"decision_id": "DEC-CFB-IDEA-TEST-001-1-AC1-Discovery", "source_run": RUN_ID, "proposal": {"proposal_id": PROPOSAL}},
    ])
    assert earlier_feedback_decision(tmp_path, RUN_ID) == {
        "decision_id": "DEC-CFB-IDEA-TEST-001-1-AC1-Discovery",
        "proposal_id": PROPOSAL,
        "source": "m8-telegram-product-decisions-log.json",
    }
    _write_json(tmp_path / "production-v1-issue-ready-decisions-log.json", [_issue_ready_decision("2026-09-23T15:18:20Z")])
    assert earlier_feedback_decision(tmp_path, RUN_ID)["source"] == "production-v1-issue-ready-decisions-log.json"
    assert earlier_feedback_decision(tmp_path, "cfb-IDEA-TEST-001-i9") is None


def test_completion_with_lost_ledger_is_backfilled_without_new_run_or_card(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    observation = _observation()
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    source_run = "cfb-IDEA-TEST-001-i9"
    _write_json(docs / "production-v1-issue-ready-decisions-log.json", [
        {"decision_id": f"DEC-PV1-ISSUE-READY-{source_run}", "run_id": source_run, "proposal_id": PROPOSAL, "result": "ready"},
    ])

    def refuse_send(_ctx):
        raise AssertionError("an already-handled completion must not send a new decision card")

    result = run_completion_feedback_bridge(
        repository=REPOSITORY,
        issue_number=9,
        root=tmp_path,
        state_dir=docs,
        dry_run=False,
        send_telegram=True,
        sender=refuse_send,
    )

    assert result["result"] == "already-handled"
    assert result["decision"]["decision_id"] == f"DEC-PV1-ISSUE-READY-{source_run}"
    assert result["consumption"] == {"status": "consumed"}
    ledger = load_consumption_ledger(docs / "completion-feedback-consumptions.json")
    assert [(item["issue_number"], item["decision_id"]) for item in ledger["consumptions"]] == [(9, f"DEC-PV1-ISSUE-READY-{source_run}")]
    assert not list(docs.glob("production-v1-run-completion-*-state.json"))
