import copy
import json
import shutil
from pathlib import Path

import pytest

from scripts.portfolio_feedback import build_m9_artifacts, write_m9_artifacts
from scripts.production_v1_runner import advance_run, create_run, load_state, save_state
from scripts.m8_callback_ingress import ingest_callback_event
from scripts.production_v1_supervisor import (
    SupervisorError,
    active_run_report,
    build_continuous_loop_sender,
    build_product_prompt_transaction,
    discover_active_runs,
    load_github_issue_observation,
    load_koki_agent_kit_observation,
    load_fleet_status_observation,
    replay_historical_runs,
    supervisor_status,
    supervise_once,
    supervise_once_from_paths,
    validate_launch_agent_plist,
)
from scripts.production_v1_continuous_loop import (
    LOOP_BLOCKED,
    LOOP_COOLDOWN,
    LOOP_WAITING_PRODUCT_DECISION,
    ContinuousLoopError,
    append_pre_implementation_review,
    continuous_loop_once,
    load_loop_state,
)
from scripts import production_v1_supervisor
from scripts.runtime_state import resolve_artifact_ref


def _artifact(root, ref, state_dir=None):
    return resolve_artifact_ref(ref, root=root, state_dir=state_dir)


ROOT = Path(__file__).resolve().parents[1]


def _existing_run(run_id="production-v1-test-001", work_item_id="WORK-1", proposal_id="PV1-EVO-TEST"):
    return create_run(
        run_id=run_id,
        run_type="existing-project",
        work_item_id=work_item_id,
        repository="kyamada1928/BookShelf",
        product_id="bookshelf",
        proposal_id=proposal_id,
    )


def _write_state(path, run):
    save_state(run, path)
    return path


def _write_fleet_registry(path, repositories):
    path.write_text(json.dumps({"schemaVersion": 1, "repositories": repositories}, indent=2) + "\n", encoding="utf-8")
    return path


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _selected_run_003_like():
    run = advance_run(
        _existing_run(
            run_id="production-v1-20260824-003",
            work_item_id="PV1-003-BOOKSHELF-EVO-007",
            proposal_id="PV1-EVO-007",
        )
    )
    run["pending_decision_context"] = {
        "decision_id": "DEC-PV1-003-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {
            "proposal_id": "PV1-EVO-007",
            "source_proposal_id": "EVO-003",
            "title": "Improve BookShelf: random_key-based public shelf retrieval",
            "objective": "Design a migration and service change for random_key-based public shelf retrieval.",
            "risks": ["Migration and RLS behavior need careful validation"],
            "dependencies": ["supabase/schema.sql", "ShelfService.fetchRandomShelf"],
            "evidence": ["README.md#今後の拡張予定", "TonariNoHondana/Services/ShelfService.swift"],
        },
        "repository": {"full_name": "kyamada1928/BookShelf"},
        "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": "PV1-EVO-007", "repository": "kyamada1928/BookShelf"},
    }
    return advance_run(run, decisions={"product": "selected"})


def _attach_valid_pending_context(run, decision_id="DEC-1"):
    run["pending_decision_context"] = copy.deepcopy(_selected_run_003_like()["pending_decision_context"])
    run["pending_decision_context"]["decision_id"] = decision_id
    run["pending_decision_context"]["run_id"] = run["run_id"]
    run["pending_decision_context"]["source_run"] = run["run_id"]
    run["pending_decision_context"]["work_item_id"] = run["work_item_id"]
    run["pending_decision_context"]["proposal"]["proposal_id"] = run["proposal_id"]
    run["pending_decision_context"]["target"]["proposal_id"] = run["proposal_id"]
    return run


def _fleet_repository(identity="kyamada1928/BookShelf", state="ACTIVE", repo_key="bookshelf"):
    owner, repo = identity.split("/", 1)
    return {
        "repoKey": repo_key,
        "owner": owner,
        "repo": repo,
        "identity": identity,
        "local": {"path": f"/tmp/{repo}", "realPath": f"/tmp/{repo}"},
        "defaultBranch": "main",
        "state": state,
        "discoveredAt": "2026-08-24T00:00:00Z",
        "activatedAt": "2026-08-24T00:00:00Z" if state == "ACTIVE" else None,
        "lastHealthCheckAt": None,
        "reasonCode": None,
    }


def test_no_active_run(tmp_path):
    assert discover_active_runs(tmp_path) == []
    assert active_run_report(tmp_path)["status"] == "no_active_run"


def test_completed_runs_ignored_including_run_001_and_run_002():
    report = active_run_report(ROOT / "docs")

    assert all(item["state"] != "COMPLETE" for item in report.get("active_runs", []))
    assert "production-v1-run-002-state.json" not in "\n".join(item["path"] for item in report.get("active_runs", []))


def test_active_persisted_run_discovered(tmp_path):
    path = _write_state(tmp_path / "production-v1-run-state.json", advance_run(_existing_run()))

    runs = discover_active_runs(tmp_path)

    assert runs == [{"run_id": "production-v1-test-001", "state": "WAITING_PRODUCT_DECISION", "path": str(path)}]


def test_multiple_active_runs_handled_explicitly(tmp_path):
    _write_state(tmp_path / "a-state.json", advance_run(_existing_run("run-a")))
    _write_state(tmp_path / "b-state.json", advance_run(_existing_run("run-b")))

    report = active_run_report(tmp_path)
    assert report["status"] == "multiple_active"
    assert [item["run_id"] for item in report["active_runs"]] == ["run-a", "run-b"]
    assert "run" not in report

    report = active_run_report(tmp_path, run_id="run-b")
    assert report["status"] == "active"
    assert report["run"]["run_id"] == "run-b"

    _write_state(tmp_path / "b-copy-state.json", advance_run(_existing_run("run-b")))
    with pytest.raises(SupervisorError, match="multiple active state files for run_id run-b"):
        active_run_report(tmp_path, run_id="run-b")


def test_run_persisted_before_telegram_prompt(tmp_path):
    run_path = tmp_path / "run-state.json"
    context_path = tmp_path / "pending-context.json"
    prompt_path = tmp_path / "prompt.json"
    run = advance_run(_existing_run())

    result = build_product_prompt_transaction(
        run,
        run_path=run_path,
        pending_context_path=context_path,
        prompt_path=prompt_path,
        decision_id="DEC-EXACT",
        target={"track": "existing-product", "product_id": "bookshelf", "proposal_id": "PV1-EVO-TEST"},
    )

    assert result["send_allowed"] is True
    assert run_path.exists()
    assert context_path.exists()
    assert prompt_path.exists()
    assert result["write_order"] == ["run_state", "pending_decision_context", "telegram_prompt"]


def test_exact_pending_decision_binding_and_unrelated_callback_ignored(tmp_path):
    run = advance_run(_existing_run())
    observations = {"product_decisions": [{"decision_id": "OTHER", "result": "selected", "source_run": run["run_id"]}]}

    result = supervise_once(run, observations)

    assert result["run"]["state"] == "WAITING_PRODUCT_DECISION"
    assert result["trusted_event"] is None


def test_approved_product_decision_auto_resumes(tmp_path):
    run = advance_run(_existing_run())
    _attach_valid_pending_context(run, decision_id="DEC-1")

    result = supervise_once(run, {"product_decisions": [{"decision_id": "DEC-1", "result": "selected", "source_run": run["run_id"]}], "fleet_status": "ACTIVE"}, root=tmp_path)

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["trusted_event"]["kind"] == "product_decision"


def test_rejected_product_decision_handled():
    run = advance_run(_existing_run())
    run["pending_decision_context"] = {"decision_id": "DEC-1"}

    result = supervise_once(run, {"product_decisions": [{"decision_id": "DEC-1", "result": "rejected", "source_run": run["run_id"]}]})

    assert result["run"]["state"] == "BLOCKED"
    assert "rejected" in result["run"]["block_reason"]


def test_deferred_product_decision_blocks_without_issue_artifacts(tmp_path):
    run = advance_run(_existing_run())
    run["pending_decision_context"] = {"decision_id": "DEC-1"}

    result = supervise_once(run, {"product_decisions": [{"decision_id": "DEC-1", "result": "deferred", "source_run": run["run_id"]}]}, root=tmp_path)

    assert result["run"]["state"] == "BLOCKED"
    assert result["run"]["block_reason"] == "product decision deferred"
    assert result["trusted_event"]["result"] == "deferred"
    assert not (tmp_path / "docs").exists()


def test_issue_discovered_by_exact_work_item_and_ambiguous_issue_fails_closed(tmp_path):
    run = advance_run(_existing_run())
    _attach_valid_pending_context(run, decision_id="DEC-1")
    run = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})

    issue = {
        "number": 29,
        "state": "OPEN",
        "labels": ["agent:ready"],
        "work_item_id": "WORK-1",
        "proposal_id": "PV1-EVO-TEST",
        "repository": "kyamada1928/BookShelf",
        "title": "Improve BookShelf: random_key-based public shelf retrieval",
        "body": "WORK-1 PV1-EVO-TEST",
    }
    ok = supervise_once(run, {"github_issues": [issue]}, root=tmp_path)
    assert ok["run"]["state"] == "AGENT_READY"
    assert ok["run"]["external_identities"]["github_issue_number"] == 29

    with pytest.raises(SupervisorError, match="ambiguous Issue"):
        supervise_once(run, {"github_issues": [issue, {**issue, "number": 30}]}, root=tmp_path)


def test_run_003_github_issue_discovery_uses_exact_work_item_proposal_and_title():
    run = _selected_run_003_like()

    observation = load_github_issue_observation(
        run,
        run_gh_api=lambda _query: {
            "items": [
                {
                    "number": 31,
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "state": "open",
                    "html_url": "https://github.com/kyamada1928/BookShelf/issues/31",
                    "body": "Work item: PV1-003-BOOKSHELF-EVO-007\nProposal: PV1-EVO-007",
                    "labels": [{"name": "agent:ready"}],
                    "repository_url": "https://api.github.com/repos/kyamada1928/BookShelf",
                }
            ]
        },
    )

    assert observation == {
        "github_issues": [
            {
                "number": 31,
                "url": "https://github.com/kyamada1928/BookShelf/issues/31",
                "state": "OPEN",
                "title": "Improve BookShelf: random_key-based public shelf retrieval",
                "body": "Work item: PV1-003-BOOKSHELF-EVO-007\nProposal: PV1-EVO-007",
                "labels": ["agent:ready"],
                "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
                "proposal_id": "PV1-EVO-007",
                "repository": "kyamada1928/BookShelf",
            }
        ]
    }


def test_run_003_agent_ready_observation_persists_issue_identity_without_write_authority(tmp_path):
    run = _selected_run_003_like()
    run = supervise_once(run, {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", run)
    registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])

    result = supervise_once_from_paths(
        run_path,
        decision_log_path=tmp_path / "missing-decision-log.json",
        fleet_registry_path=registry,
        root=tmp_path,
        github_issue_loader=lambda current_run: {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": ["agent:ready"],
                    "work_item_id": current_run["work_item_id"],
                    "proposal_id": current_run["proposal_id"],
                    "repository": current_run["repository"],
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                }
            ]
        },
    )

    assert result["run"]["state"] == "AGENT_READY"
    assert result["run"]["external_identities"]["github_issue_number"] == 31
    assert result["run"]["authority"]["implementation_write_approved"] is False
    assert result["run"]["authority"]["target_repository_write_allowed"] is False


def test_run_003_missing_agent_ready_remains_waiting(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]

    result = supervise_once(
        run,
        {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": [],
                    "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
                    "proposal_id": "PV1-EVO-007",
                    "repository": "kyamada1928/BookShelf",
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                }
            ]
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["run"]["external_identities"]["github_issue_number"] == 31


def test_stale_waiting_agent_ready_accepts_later_lifecycle_label(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]

    result = supervise_once(
        run,
        {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": ["agent:pr-open"],
                    "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
                    "proposal_id": "PV1-EVO-007",
                    "repository": "kyamada1928/BookShelf",
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                }
            ]
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "IMPLEMENTATION_RUNNING"
    assert result["trusted_event"] == {"kind": "agent_ready", "issue_number": 31}
    assert result["run"]["authority"]["agent_ready_auto_added"] is False


def test_stale_waiting_agent_ready_accepts_exact_linked_merged_pr(tmp_path):
    shutil.copytree(ROOT / "docs", tmp_path / "docs", dirs_exist_ok=True)
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]

    result = supervise_once(
        run,
        {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": [],
                    "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
                    "proposal_id": "PV1-EVO-007",
                    "repository": "kyamada1928/BookShelf",
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                    "linked_pull_requests": [{"number": 32, "state": "MERGED", "merge_sha": "abc123"}],
                }
            ],
            "merge_approval": {"approved": True, "pr_number": 32},
            "agent_done": True,
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "COMPLETE"
    assert result["run"]["external_identities"]["github_issue_number"] == 31
    assert result["run"]["external_identities"]["pull_request_number"] == 32
    assert result["run"]["authority"]["implementation_write_approved"] is False


def test_merged_linked_pr_without_agent_done_waits_at_merged(tmp_path):
    shutil.copytree(ROOT / "docs", tmp_path / "docs", dirs_exist_ok=True)
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]

    result = supervise_once(
        run,
        {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": ["agent:pr-open"],
                    "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
                    "proposal_id": "PV1-EVO-007",
                    "repository": "kyamada1928/BookShelf",
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                    "linked_pull_requests": [{"number": 32, "state": "MERGED", "merge_sha": "abc123"}],
                }
            ],
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "MERGED"
    assert result["run"]["last_observed_external_state"]["agent_done"] is None
    assert result["run"]["authority"]["auto_merge_allowed"] is False
    assert result["run"]["human_decisions"].get("final_merge") is None


def _selected_run_009_like():
    run = advance_run(
        _existing_run(
            run_id="production-v1-20260824-009",
            work_item_id="PV1-009-BOOKSHELF-EVO-013",
            proposal_id="PV1-EVO-013",
        )
    )
    run["pending_decision_context"] = {
        "decision_id": "DEC-PV1-009-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "completed_source_run": "production-v1-20260824-008",
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {
            "proposal_id": "PV1-EVO-013",
            "source_proposal_id": "EVO-008",
            "title": "Improve BookShelf: Direct messages are listed as unimplemented",
            "objective": "Define the smallest messaging contract implied by the documented DM gap before building delivery infrastructure.",
            "proposed_change": "Define the smallest messaging contract implied by the documented DM gap before building delivery infrastructure.",
            "risks": ["Messaging policy, privacy, and moderation requirements are unspecified"],
            "dependencies": ["README.md#未実装"],
            "evidence": ["README.md#未実装"],
        },
        "repository": {"full_name": "kyamada1928/BookShelf"},
        "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": "PV1-EVO-013", "repository": "kyamada1928/BookShelf"},
    }
    return advance_run(run, decisions={"product": "selected"})


def _issue_009(*, labels=None, linked_pull_requests=None):
    issue = {
        "number": 41,
        "state": "OPEN",
        "labels": list(labels or ["agent:ready"]),
        "work_item_id": "PV1-009-BOOKSHELF-EVO-013",
        "proposal_id": "PV1-EVO-013",
        "repository": "kyamada1928/BookShelf",
        "title": "Improve BookShelf: Direct messages are listed as unimplemented",
        "body": "PV1-009-BOOKSHELF-EVO-013 PV1-EVO-013",
    }
    if linked_pull_requests is not None:
        issue["linked_pull_requests"] = copy.deepcopy(linked_pull_requests)
    return issue


def _seed_feedback_docs(tmp_path):
    dest = tmp_path / "docs"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "docs/m5-e2e-trial-bookshelf-evo-001.json", dest / "m5-e2e-trial-bookshelf-evo-001.json")
    shutil.copy(ROOT / "docs/m7-final-closeout-return-deadline-theater.json", dest / "m7-final-closeout-return-deadline-theater.json")
    shutil.copy(ROOT / "docs/m8-telegram-product-decisions-log.json", dest / "m8-telegram-product-decisions-log.json")
    shutil.copytree(ROOT / "docs/m4-managed-trial", dest / "m4-managed-trial", dirs_exist_ok=True)
    return dest


def _waiting_final_merge_run_009(tmp_path):
    _seed_feedback_docs(tmp_path)
    run = supervise_once(_selected_run_009_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    run = supervise_once(run, {"github_issues": [_issue_009()]}, root=tmp_path)["run"]
    result = supervise_once(
        run,
        {
            "koki_agent_kit": {"write_approval": "approved", "implementation_running": True},
            "pull_request": {"number": 42, "state": "OPEN", "merge_sha": None},
        },
        root=tmp_path,
    )
    assert result["run"]["state"] == "WAITING_FINAL_MERGE"
    assert result["run"]["last_observed_external_state"]["pull_request"]["state"] == "OPEN"
    assert result["run"]["last_observed_external_state"]["github_issue"]["labels"] == ["agent:ready"]
    assert result["run"]["human_decisions"].get("final_merge") is None
    return result["run"]


def _github_merged_agent_done_observation():
    return {
        "github_issues": [
            _issue_009(
                labels=["agent:done"],
                linked_pull_requests=[
                    {
                        "number": 42,
                        "state": "MERGED",
                        "merge_sha": "cafebabe42",
                        "merged_at": "2026-09-05T13:20:46Z",
                    }
                ],
            )
        ]
    }


def test_waiting_final_merge_stale_open_pr_reconciles_exact_github_merged_and_agent_done(tmp_path):
    run = _waiting_final_merge_run_009(tmp_path)

    result = supervise_once(
        run,
        {
            **_github_merged_agent_done_observation(),
            "koki_agent_kit": {"write_claim_state": "pr-open", "implementation_running": True},
            "pull_request": {"number": 42, "state": "OPEN", "merge_sha": None},
        },
        root=tmp_path,
    )

    observed = result["run"]["last_observed_external_state"]
    assert result["run"]["state"] == "COMPLETE"
    assert result["run"]["human_decisions"] == {"product": "selected", "agent_ready": "approved"}
    assert result["run"]["human_decisions"].get("final_merge") is None
    assert observed["github_issue"]["number"] == 41
    assert observed["github_issue"]["labels"] == ["agent:done"]
    assert observed["pull_request"]["number"] == 42
    assert observed["pull_request"]["state"] == "MERGED"
    assert observed["pull_request"]["merge_sha"] == "cafebabe42"
    assert observed["agent_done"] is True
    assert result["run"]["external_recovery"]["final_merge"]["kind"] == "out_of_band_github_merge"
    assert result["run"]["external_recovery"]["final_merge"]["telegram_merge_approval_observed"] is False
    assert result["run"]["authority"]["auto_merge_allowed"] is False


def test_issue_ready_replay_does_not_clobber_later_github_merge_observation(tmp_path):
    run = _waiting_final_merge_run_009(tmp_path)
    run["issue_ready_gate"] = {
        "agent_ready_label_applied": True,
        "approval": {
            "result": "ready",
            "run_id": run["run_id"],
            "work_item_id": run["work_item_id"],
            "proposal_id": run["proposal_id"],
        },
        "github_issue": {"number": 41, "url": "https://github.com/kyamada1928/BookShelf/issues/41"},
    }

    result = supervise_once(
        run,
        {
            **_github_merged_agent_done_observation(),
            "issue_ready_decisions": [
                {
                    "result": "ready",
                    "run_id": run["run_id"],
                    "work_item_id": run["work_item_id"],
                    "proposal_id": run["proposal_id"],
                }
            ],
            "pull_request": {"number": 42, "state": "OPEN", "merge_sha": None},
        },
        root=tmp_path,
    )

    observed = result["run"]["last_observed_external_state"]
    assert result["run"]["state"] == "COMPLETE"
    assert result["run"]["human_decisions"].get("final_merge") is None
    assert observed["github_issue"]["labels"] == ["agent:done"]
    assert observed["pull_request"]["state"] == "MERGED"
    assert observed["agent_done"] is True


def test_waiting_final_merge_refresh_polls_github_despite_stale_kit_pr_open(tmp_path):
    run = _waiting_final_merge_run_009(tmp_path)
    run_path = _write_state(tmp_path / "docs/production-v1-run-009-state.json", run)
    loader_calls = []

    def github_issue_loader(current_run):
        loader_calls.append(current_run["state"])
        return _github_merged_agent_done_observation()

    result = supervise_once_from_paths(
        run_path,
        decision_log_path=tmp_path / "missing-log.json",
        issue_ready_log_path=tmp_path / "missing-issue-ready.json",
        fleet_registry_path=_write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")]),
        root=tmp_path,
        github_issue_loader=github_issue_loader,
        agent_kit_loader=lambda _run: {
            "koki_agent_kit": {"write_claim_state": "pr-open", "implementation_running": True},
            "pull_request": {"number": 42, "state": "OPEN", "merge_sha": None},
        },
    )

    assert loader_calls == ["WAITING_FINAL_MERGE"]
    assert result["run"]["state"] == "COMPLETE"
    assert result["run"]["human_decisions"].get("final_merge") is None
    assert result["run"]["last_observed_external_state"]["pull_request"]["state"] == "MERGED"
    assert result["run"]["last_observed_external_state"]["github_issue"]["labels"] == ["agent:done"]


def test_waiting_final_merge_out_of_band_reconcile_restart_is_idempotent(tmp_path):
    run = _waiting_final_merge_run_009(tmp_path)
    run_path = _write_state(tmp_path / "docs/production-v1-run-009-state.json", run)
    registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])

    def github_issue_loader(_current_run):
        return _github_merged_agent_done_observation()

    first = supervise_once_from_paths(
        run_path,
        decision_log_path=tmp_path / "missing-log.json",
        issue_ready_log_path=tmp_path / "missing-issue-ready.json",
        fleet_registry_path=registry,
        root=tmp_path,
        github_issue_loader=github_issue_loader,
        agent_kit_loader=lambda _run: {"koki_agent_kit": {}, "pull_request": {"number": 42, "state": "OPEN"}},
    )["run"]
    second = supervise_once_from_paths(
        run_path,
        decision_log_path=tmp_path / "missing-log.json",
        issue_ready_log_path=tmp_path / "missing-issue-ready.json",
        fleet_registry_path=registry,
        root=tmp_path,
        github_issue_loader=github_issue_loader,
        agent_kit_loader=lambda _run: {"koki_agent_kit": {}, "pull_request": {"number": 42, "state": "OPEN"}},
    )["run"]

    assert first["state"] == second["state"] == "COMPLETE"
    assert len(first["transitions"]) == len(second["transitions"])
    assert first["human_decisions"].get("final_merge") is None
    assert second["external_recovery"]["final_merge"] == first["external_recovery"]["final_merge"]


def test_waiting_final_merge_unrelated_pr_does_not_reconcile(tmp_path):
    run = _waiting_final_merge_run_009(tmp_path)

    with pytest.raises(SupervisorError, match="conflicting PR identity"):
        supervise_once(
            run,
            {
                "github_issues": [
                    _issue_009(
                        labels=["agent:done"],
                        linked_pull_requests=[{"number": 99, "state": "MERGED", "merge_sha": "latest"}],
                    )
                ],
                "agent_done": True,
            },
            root=tmp_path,
        )

    stayed = supervise_once(
        run,
        {
            "github_issues": [
                {
                    "number": 99,
                    "state": "OPEN",
                    "labels": ["agent:done"],
                    "work_item_id": "PV1-008-BOOKSHELF-EVO-012",
                    "proposal_id": "PV1-EVO-012",
                    "repository": "kyamada1928/BookShelf",
                    "title": "unrelated",
                    "body": "PV1-008-BOOKSHELF-EVO-012",
                    "linked_pull_requests": [{"number": 100, "state": "MERGED", "merge_sha": "other"}],
                }
            ]
        },
        root=tmp_path,
    )["run"]

    assert stayed["state"] == "WAITING_FINAL_MERGE"
    assert stayed["last_observed_external_state"]["pull_request"]["state"] == "OPEN"
    assert stayed["human_decisions"].get("final_merge") is None


def test_bound_github_observation_uses_recorded_issue_and_pr_not_latest():
    run = _selected_run_009_like()
    run["state"] = "WAITING_FINAL_MERGE"
    run["external_identities"]["github_issue_number"] = 41
    run["external_identities"]["pull_request_number"] = 42
    endpoints = []

    def get_json(endpoint, *fields):
        endpoints.append(endpoint)
        if endpoint == "repos/kyamada1928/BookShelf/issues/41":
            return {
                "number": 41,
                "title": "Improve BookShelf: Direct messages are listed as unimplemented",
                "state": "open",
                "html_url": "https://github.com/kyamada1928/BookShelf/issues/41",
                "body": "PV1-009-BOOKSHELF-EVO-013 PV1-EVO-013",
                "labels": [{"name": "agent:done"}],
            }
        if endpoint == "repos/kyamada1928/BookShelf/pulls/42":
            return {
                "number": 42,
                "state": "closed",
                "merged": True,
                "merged_at": "2026-09-05T13:20:46Z",
                "merge_commit_sha": "cafebabe42",
                "html_url": "https://github.com/kyamada1928/BookShelf/pull/42",
            }
        raise AssertionError(endpoint)

    observation = load_github_issue_observation(run, get_json=get_json)

    assert endpoints == [
        "repos/kyamada1928/BookShelf/issues/41",
        "repos/kyamada1928/BookShelf/pulls/42",
    ]
    assert observation["github_issues"][0]["number"] == 41
    assert observation["github_issues"][0]["labels"] == ["agent:done"]
    assert observation["github_issues"][0]["linked_pull_requests"] == [
        {
            "number": 42,
            "state": "MERGED",
            "merge_sha": "cafebabe42",
            "merged_at": "2026-09-05T13:20:46Z",
            "url": "https://github.com/kyamada1928/BookShelf/pull/42",
        }
    ]


def test_bound_github_observation_accepts_recorded_issue_when_body_omits_proposal_id():
    run = _selected_run_009_like()
    run["state"] = "WAITING_FINAL_MERGE"
    run["external_identities"]["github_issue_number"] = 41
    run["external_identities"]["pull_request_number"] = 42

    def get_json(endpoint, *fields):
        if endpoint == "repos/kyamada1928/BookShelf/issues/41":
            return {
                "number": 41,
                "title": "Improve BookShelf: Direct messages are listed as unimplemented",
                "state": "open",
                "html_url": "https://github.com/kyamada1928/BookShelf/issues/41",
                "body": "PV1-009-BOOKSHELF-EVO-013",
                "labels": [{"name": "agent:done"}],
            }
        if endpoint == "repos/kyamada1928/BookShelf/pulls/42":
            return {
                "number": 42,
                "state": "closed",
                "merged": True,
                "merged_at": "2026-09-05T13:20:46Z",
                "merge_commit_sha": "cafebabe42",
                "html_url": "https://github.com/kyamada1928/BookShelf/pull/42",
            }
        raise AssertionError(endpoint)

    observation = load_github_issue_observation(run, get_json=get_json)

    assert observation["github_issues"][0]["number"] == 41
    assert observation["github_issues"][0]["work_item_id"] == "PV1-009-BOOKSHELF-EVO-013"
    assert observation["github_issues"][0]["linked_pull_requests"][0]["number"] == 42
    assert observation["github_issues"][0]["linked_pull_requests"][0]["state"] == "MERGED"


def test_linked_pr_must_match_exact_issue_not_latest_pr(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]

    result = supervise_once(
        run,
        {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": [],
                    "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
                    "proposal_id": "PV1-EVO-007",
                    "repository": "kyamada1928/BookShelf",
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                    "linked_pull_requests": [],
                }
            ],
            "pull_request": {"number": 99, "state": "MERGED", "merge_sha": "latest"},
            "merge_approval": {"approved": True, "pr_number": 99},
            "agent_done": True,
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["run"]["external_identities"].get("pull_request_number") == 99
    assert result["run"]["authority"]["implementation_write_approved"] is False


def test_unrelated_and_historical_issues_do_not_satisfy_run_003(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]

    result = supervise_once(
        run,
        {
            "github_issues": [
                {"number": 25, "state": "OPEN", "labels": ["agent:ready"], "work_item_id": "PV1-001-BOOKSHELF-EVO-001", "proposal_id": "PV1-EVO-001"},
                {"number": 27, "state": "OPEN", "labels": ["agent:ready"], "work_item_id": "PV1-002-BOOKSHELF-EVO-006", "proposal_id": "PV1-EVO-006"},
                {"number": 29, "state": "OPEN", "labels": ["agent:ready"], "body": "PV1-EVO-007 without the current work item"},
            ]
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["run"]["last_observed_external_state"]["github_issue"] is None


def test_run_003_ambiguous_github_issue_match_fails_closed(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    issue = {
        "state": "OPEN",
        "labels": ["agent:ready"],
        "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
        "proposal_id": "PV1-EVO-007",
        "repository": "kyamada1928/BookShelf",
        "title": "Improve BookShelf: random_key-based public shelf retrieval",
        "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
    }

    with pytest.raises(SupervisorError, match="ambiguous Issue"):
        supervise_once(run, {"github_issues": [{**issue, "number": 31}, {**issue, "number": 32}]})


def test_restart_polling_is_idempotent_after_issue_identity_persisted(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", run)
    registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])

    def github_issue_loader(current_run):
        return {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": ["agent:ready"],
                    "work_item_id": current_run["work_item_id"],
                    "proposal_id": current_run["proposal_id"],
                    "repository": current_run["repository"],
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                }
            ]
        }

    first = supervise_once_from_paths(
        run_path,
        decision_log_path=tmp_path / "missing-log.json",
        fleet_registry_path=registry,
        root=tmp_path,
        github_issue_loader=github_issue_loader,
        agent_kit_loader=lambda _run: {"koki_agent_kit": {}},
    )["run"]
    second = supervise_once_from_paths(
        run_path,
        decision_log_path=tmp_path / "missing-log.json",
        fleet_registry_path=registry,
        root=tmp_path,
        github_issue_loader=github_issue_loader,
        agent_kit_loader=lambda _run: {"koki_agent_kit": {}},
    )["run"]

    assert first["state"] == second["state"] == "AGENT_READY"
    assert len(first["transitions"]) == len(second["transitions"])


def test_kit_blocked_label_moves_legacy_implementation_running_to_agent_blocked_and_back(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    run["state"] = "IMPLEMENTATION_RUNNING"
    run["human_decisions"]["agent_ready"] = "approved"
    run["external_identities"]["github_issue_number"] = 31
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", run)
    registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])
    labels = {"current": ["agent:blocked"]}

    def github_issue_loader(current_run):
        return {
            "github_issues": [
                {
                    "number": 31,
                    "state": "OPEN",
                    "labels": list(labels["current"]),
                    "work_item_id": current_run["work_item_id"],
                    "proposal_id": current_run["proposal_id"],
                    "repository": current_run["repository"],
                    "title": "Improve BookShelf: random_key-based public shelf retrieval",
                    "body": "PV1-003-BOOKSHELF-EVO-007 PV1-EVO-007",
                }
            ]
        }

    def tick():
        return supervise_once_from_paths(
            run_path,
            decision_log_path=tmp_path / "missing-log.json",
            fleet_registry_path=registry,
            root=tmp_path,
            github_issue_loader=github_issue_loader,
            agent_kit_loader=lambda _run: {"koki_agent_kit": {}},
        )["run"]

    blocked = tick()
    assert blocked["state"] == "AGENT_BLOCKED"
    assert blocked["pending_gate"]["gate"] == "agent_kit_recovery"
    assert "Issue #31" in blocked["pending_gate"]["required_action"]

    labels["current"] = ["agent:ready"]
    assert tick()["state"] == "AGENT_READY"

    labels["current"] = ["agent:running"]
    assert tick()["state"] == "IMPLEMENTATION_RUNNING"


def test_consumed_agent_ready_and_write_approved_state_reconciles_forward_from_exact_issue(tmp_path):
    shutil.copytree(ROOT / "docs", tmp_path / "docs", dirs_exist_ok=True)
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    run["external_identities"]["github_issue_number"] = 31
    state_root = tmp_path / "agent-kit-state"
    repo_dir = "kyamada1928--BookShelf"
    _write_json(
        state_root / "claims" / repo_dir / "issue-31" / "claim.json",
        {
            "schemaVersion": 1,
            "runId": "read-run",
            "repositoryOwner": "kyamada1928",
            "repositoryName": "BookShelf",
            "issueNumber": 31,
            "state": "analyzed",
        },
    )
    _write_json(
        state_root / "write-claims" / repo_dir / "issue-31" / "claim.json",
        {
            "schemaVersion": 1,
            "runId": "write-run",
            "repositoryOwner": "kyamada1928",
            "repositoryName": "BookShelf",
            "issueNumber": 31,
            "state": "merged",
            "pullRequestNumber": 32,
            "mergedCommitSha": "91c3b0cdf24318cb4376f8cac06019e809a95c80",
        },
    )
    _write_json(
        state_root / "dispatch-requests" / repo_dir / "issue-31" / "request.json",
        {
            "schemaVersion": 1,
            "repositoryOwner": "kyamada1928",
            "repositoryName": "BookShelf",
            "issueNumber": 31,
            "state": "consumed",
        },
    )
    _write_json(
        state_root / "notifications" / "actions" / "aa" / "token" / "interaction.json",
        {
            "schemaVersion": 1,
            "repositoryOwner": "kyamada1928",
            "repositoryName": "BookShelf",
            "issueNumber": 31,
            "notificationEventType": "approval-needed",
            "state": "consumed",
            "resultAction": "approve",
            "consumedAt": "2026-08-24T14:19:57.433Z",
        },
    )

    observations = load_koki_agent_kit_observation(run, state_root=state_root)
    result = supervise_once(run, observations, root=tmp_path)

    assert observations["koki_agent_kit"]["agent_ready_consumed"] is True
    assert observations["koki_agent_kit"]["write_approval"] == "approved"
    assert result["run"]["state"] == "COMPLETE"
    assert result["run"]["external_identities"]["pull_request_number"] == 32
    assert result["run"]["authority"]["implementation_write_approved"] is False


def test_write_approval_requires_consumed_action_and_dispatch_correlation(tmp_path):
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    run["external_identities"]["github_issue_number"] = 31
    state_root = tmp_path / "agent-kit-state"
    repo_dir = "kyamada1928--BookShelf"
    _write_json(
        state_root / "claims" / repo_dir / "issue-31" / "claim.json",
        {"schemaVersion": 1, "repositoryOwner": "kyamada1928", "repositoryName": "BookShelf", "issueNumber": 31, "state": "analyzed"},
    )
    _write_json(
        state_root / "write-claims" / repo_dir / "issue-31" / "claim.json",
        {"schemaVersion": 1, "repositoryOwner": "kyamada1928", "repositoryName": "BookShelf", "issueNumber": 31, "state": "running"},
    )

    observations = load_koki_agent_kit_observation(run, state_root=state_root)
    result = supervise_once(run, observations, root=tmp_path)

    assert "write_approval" not in observations["koki_agent_kit"]
    assert result["run"]["state"] == "IMPLEMENTATION_RUNNING"
    assert result["run"]["last_observed_external_state"]["write_approval"] is None


def test_forward_only_reconciliation_does_not_reset_complete_run(tmp_path):
    shutil.copytree(ROOT / "docs", tmp_path / "docs", dirs_exist_ok=True)
    run = supervise_once(_selected_run_003_like(), {"fleet_status": "ACTIVE"}, root=tmp_path)["run"]
    run = supervise_once(
        run,
        {
            "github_issues": [{"number": 31, "labels": ["agent:ready"], "work_item_id": run["work_item_id"], "proposal_id": run["proposal_id"], "repository": run["repository"], "title": "Improve BookShelf: random_key-based public shelf retrieval", "body": run["work_item_id"]}],
            "pull_request": {"number": 32, "state": "MERGED", "merge_sha": "sha"},
            "merge_approval": {"approved": True, "pr_number": 32},
            "agent_done": True,
        },
        root=tmp_path,
    )["run"]

    replay = supervise_once(run, {"github_issues": []}, root=tmp_path)

    assert replay["run"]["state"] == "COMPLETE"
    assert len(replay["run"]["transitions"]) == len(run["transitions"])


def test_launch_agent_uses_project_venv_and_pid_file():
    info = validate_launch_agent_plist(ROOT / "ops/launchagents/com.koki.idea-foundry.production-v1-supervisor.plist")

    assert info["label"] == "com.koki.idea-foundry.production-v1-supervisor"
    assert info["program"] == "/Users/example/workplaces/idea-foundry/.venv/bin/python"
    assert info["has_pid_file"] is True
    assert info["has_fixed_run_id"] is False
    assert info["run_id"] is None
    assert info["state_dir"] is None
    assert info["working_directory"].endswith("/idea-foundry")
    assert "/opt/homebrew/bin" in info["path"].split(":")


def test_duplicate_supervisor_start_is_prevented(tmp_path):
    pid_file = tmp_path / "supervisor.pid"
    pid_file.write_text("123\n", encoding="utf-8")

    original = production_v1_supervisor._supervisor_already_running
    production_v1_supervisor._supervisor_already_running = lambda path: path == pid_file
    try:
        with pytest.raises(SupervisorError, match="already running"):
            production_v1_supervisor._write_pid(pid_file)
    finally:
        production_v1_supervisor._supervisor_already_running = original


def test_write_approval_and_implementation_reconciliation():
    run = advance_run(_existing_run(), decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE"})

    result = supervise_once(run, {"koki_agent_kit": {"write_approval": "approved", "implementation_running": True}})

    assert result["run"]["state"] == "IMPLEMENTATION_RUNNING"
    assert result["run"]["last_observed_external_state"]["write_approval"] == "approved"
    assert result["run"]["authority"]["implementation_write_approved"] is False


def test_pr_identity_binding_and_merged_pr_auto_reconciles_complete(tmp_path):
    shutil.copytree(ROOT / "docs", tmp_path / "docs", dirs_exist_ok=True)
    run = advance_run(_existing_run(), decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE"})

    result = supervise_once(
        run,
        {
            "koki_agent_kit": {"write_approval": "approved", "implementation_running": True},
            "pull_request": {"number": 30, "state": "MERGED", "merge_sha": "abc123"},
            "merge_approval": {"approved": True, "pr_number": 30},
            "agent_done": True,
            "m9_feedback": {"status": "appended"},
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "COMPLETE"
    assert result["run"]["external_identities"]["pull_request_number"] == 30
    assert result["run"]["external_identities"]["merge_sha"] == "abc123"


def test_repeated_polling_restart_and_external_state_ahead_are_idempotent(tmp_path):
    shutil.copytree(ROOT / "docs", tmp_path / "docs", dirs_exist_ok=True)
    path = tmp_path / "state.json"
    run = advance_run(_existing_run())
    _attach_valid_pending_context(run, decision_id="DEC-1")
    _write_state(path, run)
    observations = {
        "product_decisions": [{"decision_id": "DEC-1", "result": "selected", "source_run": run["run_id"]}],
        "fleet_status": "ACTIVE",
        "github_issues": [
            {
                "number": 29,
                "state": "OPEN",
                "labels": ["agent:ready"],
                "work_item_id": "WORK-1",
                "proposal_id": "PV1-EVO-TEST",
                "repository": "kyamada1928/BookShelf",
                "title": "Improve BookShelf: random_key-based public shelf retrieval",
                "body": "WORK-1 PV1-EVO-TEST",
            }
        ],
        "pull_request": {"number": 30, "state": "MERGED", "merge_sha": "abc123"},
        "merge_approval": {"approved": True, "pr_number": 30},
        "agent_done": True,
    }

    first = supervise_once(json.loads(path.read_text()), observations, root=tmp_path)["run"]
    second = supervise_once(first, observations, root=tmp_path)["run"]

    assert second["state"] == first["state"] == "COMPLETE"
    assert len(second["transitions"]) == len(first["transitions"])


def test_supervisor_consumes_newly_appended_m8_decision_from_log_after_restart(tmp_path):
    run = advance_run(_existing_run(run_id="production-v1-20260824-003", work_item_id="PV1-003-BOOKSHELF-EVO-007"))
    run["pending_decision_context"] = {
        "trial_id": "production-v1-20260824-003",
        "run_id": "production-v1-20260824-003",
        "source_run": "production-v1-20260824-003",
        "decision_id": "DEC-PV1-003-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
        "target": {
            "track": "existing-product",
            "product_id": "bookshelf",
            "proposal_id": "PV1-EVO-007",
            "repository": "kyamada1928/BookShelf",
        },
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {
            "proposal_id": "PV1-EVO-007",
            "title": "Improve BookShelf",
            "objective": "Design a migration and service change for random_key-based public shelf retrieval.",
            "risks": ["Migration and RLS behavior need careful validation"],
            "dependencies": ["supabase/schema.sql", "ShelfService.fetchRandomShelf"],
        },
        "repository": {"full_name": "kyamada1928/BookShelf"},
        "observed_at": "2026-08-24T00:00:00Z",
    }
    run_path = _write_state(tmp_path / "state.json", run)
    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "m8-log.json"
    fleet_registry_path = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="DISCOVERED")])
    context_path.write_text(json.dumps(run["pending_decision_context"], indent=2) + "\n", encoding="utf-8")
    log_path.write_text("[]\n", encoding="utf-8")
    ingest_callback_event(
        "m8:v1:approve:DEC-PV1-003-PRODUCT-001",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "518"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )

    result = supervise_once_from_paths(run_path, decision_log_path=log_path, fleet_registry_path=fleet_registry_path, root=tmp_path)
    replay = supervise_once_from_paths(run_path, decision_log_path=log_path, fleet_registry_path=fleet_registry_path, root=tmp_path)

    assert result["run"]["state"] == "WAITING_FLEET_ACTIVE"
    assert result["trusted_event"] == {"kind": "product_decision", "decision_id": "DEC-PV1-003-PRODUCT-001", "result": "selected"}
    assert replay["run"]["state"] == "WAITING_FLEET_ACTIVE"


def test_fleet_registry_live_active_observation(tmp_path):
    registry_path = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])

    observation = load_fleet_status_observation("kyamada1928/BookShelf", registry_path=registry_path)

    assert observation == {"fleet_status": "ACTIVE"}


def test_fleet_registry_non_active_observation(tmp_path):
    registry_path = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="BLOCKED")])

    observation = load_fleet_status_observation("kyamada1928/BookShelf", registry_path=registry_path)

    assert observation == {"fleet_status": "BLOCKED"}


def test_fleet_registry_unknown_repository_fails_closed(tmp_path):
    registry_path = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(identity="kyamada1928/idea-foundry", repo_key="idea-foundry")])

    with pytest.raises(SupervisorError, match="Fleet repository not found"):
        load_fleet_status_observation("kyamada1928/BookShelf", registry_path=registry_path)


def test_fleet_registry_ambiguous_identity_fails_closed(tmp_path):
    registry_path = _write_fleet_registry(
        tmp_path / "fleet-registry.json",
        [
            _fleet_repository(identity="kyamada1928/BookShelf", repo_key="bookshelf-a"),
            _fleet_repository(identity="kyamada1928/BookShelf", repo_key="bookshelf-b"),
        ],
    )

    with pytest.raises(SupervisorError, match="ambiguous Fleet repository identity"):
        load_fleet_status_observation("kyamada1928/BookShelf", registry_path=registry_path)


def _complete_run(run_id="production-v1-20260824-003", proposal_id="PV1-EVO-007", work_item_id="PV1-003-BOOKSHELF-EVO-007"):
    run = _selected_run_003_like()
    run["run_id"] = run_id
    run["proposal_id"] = proposal_id
    run["work_item_id"] = work_item_id
    run["state"] = "COMPLETE"
    run["external_identities"]["github_issue_number"] = 31
    run["external_identities"]["pull_request_number"] = 32
    return run


def _complete_run_004():
    run = _complete_run(
        run_id="production-v1-20260824-004",
        proposal_id="PV1-EVO-008",
        work_item_id="PV1-004-BOOKSHELF-EVO-008",
    )
    run["pending_decision_context"]["decision_id"] = "DEC-PV1-004-PRODUCT-001"
    run["pending_decision_context"]["run_id"] = run["run_id"]
    run["pending_decision_context"]["source_run"] = run["run_id"]
    run["pending_decision_context"]["work_item_id"] = run["work_item_id"]
    run["pending_decision_context"]["completed_source_run"] = "production-v1-20260824-003"
    run["pending_decision_context"]["proposal"]["proposal_id"] = run["proposal_id"]
    run["pending_decision_context"]["proposal"]["source_proposal_id"] = "EVO-004"
    run["pending_decision_context"]["target"]["proposal_id"] = run["proposal_id"]
    run["feedback"] = {
        "m9_feedback_connected": True,
        "mode": "local_replay",
        "normalized_outcome_count": 11,
        "portfolio_product_count": 4,
    }
    return run


def _loop_with_pending_004(docs):
    _write_json(
        docs / "production-v1-continuous-loop-state.json",
        {
            "schema_version": 1,
            "state": "WAITING_PRODUCT_DECISION",
            "active_repository": "kyamada1928/BookShelf",
            "completed_run_observations": [
                {
                    "run_id": "production-v1-20260824-003",
                    "path": str(docs / "production-v1-run-003-state.json"),
                    "observed_at": "2026-08-25T13:39:16Z",
                }
            ],
            "candidate_attempts": 1,
            "pending_decision": {
                "decision_id": "DEC-PV1-004-PRODUCT-001",
                "run_id": "production-v1-20260824-004",
                "proposal_id": "PV1-EVO-008",
                "source_proposal_id": "EVO-004",
                "work_item_id": "PV1-004-BOOKSHELF-EVO-008",
                "repository": "kyamada1928/BookShelf",
                "run_state_path": "production-v1-run-004-state.json",
                "pending_context_path": "production-v1-run-004-pending-decision-context.json",
                "current_pending_context_path": "production-v1-current-pending-decision-context.json",
                "prompt_path": "production-v1-run-004-product-decision-prompt.json",
                "telegram_send_state": "sent",
            },
            "rejected_decisions": [],
            "not_selected_proposal_ids": [],
            "implemented_exclusions": ["EVO-001", "PV1-EVO-005", "PV1-EVO-006", "PV1-EVO-007"],
            "learning_context": None,
            "cooldown_reason": None,
            "block_reason": None,
            "updated_at": "2026-08-25T14:31:36Z",
        },
    )


def test_complete_from_out_of_band_merge_prepares_next_run_exactly_once(tmp_path):
    docs = tmp_path / "docs"
    run = supervise_once(
        _waiting_final_merge_run_009(tmp_path),
        {
            **_github_merged_agent_done_observation(),
            "pull_request": {"number": 42, "state": "OPEN", "merge_sha": None},
        },
        root=tmp_path,
    )["run"]
    assert run["state"] == "COMPLETE"
    assert run["human_decisions"].get("final_merge") is None
    _write_state(docs / "production-v1-run-009-state.json", run)
    # Isolate from the live decision log copied by _seed_feedback_docs. A selected
    # DEC-PV1-010-PRODUCT-001 there would auto-advance the newly prepared Run #010.
    (docs / "m8-telegram-product-decisions-log.json").write_text("[]\n", encoding="utf-8")
    sent = []

    first = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-010"})
    second = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "should-not-send-011"})

    assert first["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert first["pending_decision"]["run_id"] == "production-v1-20260824-010"
    assert (docs / "production-v1-run-010-state.json").exists()
    assert not (docs / "production-v1-run-011-state.json").exists()
    assert second["pending_decision"]["run_id"] == "production-v1-20260824-010"
    assert [prompt["run_id"] for prompt in sent] == ["production-v1-20260824-010"]


def test_complete_triggers_preparing_next_run_and_persists_before_telegram(tmp_path):
    docs = tmp_path / "docs"
    run_path = _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    sent = []

    result = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-1"})

    assert result["state"] == LOOP_WAITING_PRODUCT_DECISION
    loop = load_loop_state(docs)
    next_run_path = docs / loop["pending_decision"]["run_state_path"]
    context_path = docs / loop["pending_decision"]["pending_context_path"]
    prompt_path = docs / loop["pending_decision"]["prompt_path"]
    assert run_path.exists()
    assert next_run_path.exists()
    assert context_path.exists()
    assert prompt_path.exists()
    assert sent[0]["callback_contract"]["approve"].endswith(loop["pending_decision"]["decision_id"])
    assert json.loads(context_path.read_text())["decision_id"] == loop["pending_decision"]["decision_id"]


def test_sender_none_records_explicit_dry_run_not_sent(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())

    result = continuous_loop_once(docs, sender=None)

    pending = result["pending_decision"]
    assert pending["telegram_send_state"] == "dry_run_not_sent"
    assert pending["telegram"]["status"] == "dry_run_not_sent"


def test_successful_sender_records_sent_and_delivery_identity(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())

    result = continuous_loop_once(docs, sender=lambda _prompt: {"provider": "telegram", "messageId": "tg-42"})

    pending = result["pending_decision"]
    assert pending["telegram_send_state"] == "sent"
    assert pending["telegram"]["messageId"] == "tg-42"


def test_sender_without_delivery_identity_fails_after_persistence(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())

    result = continuous_loop_once(docs, sender=lambda _prompt: {"status": "accepted"})

    pending = result["pending_decision"]
    assert pending["telegram_send_state"] == "failed_after_persistence"
    assert "durable delivery identity" in pending["telegram_error"]
    assert (docs / pending["run_state_path"]).exists()


def test_failed_send_retries_same_decision_after_restart_without_duplicate_run(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    attempts = []

    first = continuous_loop_once(docs, sender=lambda _prompt: (_ for _ in ()).throw(RuntimeError("telegram unavailable")))
    second = continuous_loop_once(docs, sender=lambda prompt: attempts.append(prompt) or {"provider": "telegram", "messageId": "tg-43"})

    assert first["pending_decision"]["decision_id"] == second["pending_decision"]["decision_id"]
    assert second["pending_decision"]["telegram_send_state"] == "sent"
    assert len(attempts) == 1
    assert len(list(docs.glob("production-v1-run-004-state.json"))) == 1


def test_live_supervisor_sender_reuses_existing_m8_button_transport(monkeypatch):
    calls = {}

    def fake_target():
        calls["resolved_target"] = True
        return "8000000001"

    def fake_send(context, *, target):
        calls["context"] = context
        calls["target"] = target
        return {"provider": "telegram", "messageId": "tg-44"}

    monkeypatch.setattr(production_v1_supervisor, "resolve_telegram_target", fake_target)
    monkeypatch.setattr(production_v1_supervisor, "send_continuous_loop_product_decision", fake_send)

    prompt = {
        "decision_context": {
            "decision_id": "DEC-PV1-004-PRODUCT-001",
            "decision_type": "existing_product_improvement_selection",
            "run_id": "production-v1-20260824-004",
            "work_item_id": "PV1-004-BOOKSHELF-EVO-008",
        }
    }
    result = build_continuous_loop_sender()(prompt)

    assert result == {"provider": "telegram", "messageId": "tg-44"}
    assert calls["resolved_target"] is True
    assert calls["target"] == "8000000001"
    assert calls["context"]["decision_id"] == "DEC-PV1-004-PRODUCT-001"


def test_m9_knowledge_consumed_and_implemented_work_excluded(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())

    result = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake-1"})
    loop = load_loop_state(docs)

    assert result["m9"]["consumed"] is True
    assert loop["learning_context"]["m9_existing_product_context"] == "docs/m9-existing-product-learning-context-bookshelf.json"
    assert loop["pending_decision"]["proposal_id"] not in {"EVO-001", "PV1-EVO-005", "PV1-EVO-006", "PV1-EVO-007"}
    assert loop["pending_decision"]["source_proposal_id"] in {"EVO-002", "EVO-003", "EVO-004", "EVO-005", "EVO-006"}
    assert "EVO-002" in loop["learning_context"]["not_selected_proposal_ids"]


def test_duplicate_complete_poll_and_restart_do_not_create_duplicate_next_run(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    sent = []

    first = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-1"})
    second = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-2"})

    assert first["state"] == second["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert len(sent) == 1
    assert len(list(docs.glob("production-v1-run-004-state.json"))) == 1


def _completed_run_004_evidence():
    """Run 004 as a real COMPLETE run records it: merged PR and terminal agent:done observed."""
    run = _complete_run_004()
    run["last_observed_external_state"] = {
        **(run.get("last_observed_external_state") or {}),
        "github_issue": {"number": 31, "state": "CLOSED"},
        "pull_request": {"number": 32, "state": "MERGED", "merge_sha": "a" * 40},
        "agent_done": True,
    }
    return run


def _m9_evidence_with_completed_run_004(tmp_path):
    """Evidence root whose M9 artifacts were replayed with run 004 COMPLETE (never the repo docs)."""
    evidence = tmp_path / "evidence"
    _seed_feedback_docs(evidence)
    _write_state(evidence / "docs" / "production-v1-run-004-state.json", _completed_run_004_evidence())
    write_m9_artifacts(evidence, build_m9_artifacts(evidence))
    return evidence


def test_complete_pending_run_reconciles_consumes_old_decision_and_creates_one_next_run(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    run_004_path = _write_state(docs / "production-v1-run-004-state.json", _complete_run_004())
    _write_json(docs / "production-v1-run-004-pending-decision-context.json", load_state(run_004_path)["pending_decision_context"])
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": "DEC-PV1-004-PRODUCT-001", "source_run": "production-v1-20260824-004", "result": "selected"}],
    )
    _loop_with_pending_004(docs)
    evidence = _m9_evidence_with_completed_run_004(tmp_path)
    sent = []

    first = continuous_loop_once(docs, evidence_root=evidence, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-005"})
    second = continuous_loop_once(docs, evidence_root=evidence, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-duplicate"})
    loop = load_loop_state(docs)

    assert first["state"] == second["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert loop["pending_decision"]["run_id"] == "production-v1-20260824-005"
    assert loop["pending_decision"]["decision_id"] == "DEC-PV1-005-PRODUCT-001"
    assert [item["run_id"] for item in loop["completed_run_observations"]].count("production-v1-20260824-004") == 1
    assert loop["consumed_decisions"][0]["decision_id"] == "DEC-PV1-004-PRODUCT-001"
    assert loop["consumed_decisions"][0]["semantics"] == "selected_completed"
    assert "PV1-EVO-008" in loop["implemented_exclusions"]
    assert "EVO-004" in loop["implemented_exclusions"]
    assert len(sent) == 1
    assert len(list(docs.glob("production-v1-run-005-state.json"))) == 1


def test_latest_complete_path_records_selected_completed_and_lineage(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-004-state.json", _complete_run_004())
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": "DEC-PV1-004-PRODUCT-001", "source_run": "production-v1-20260824-004", "result": "selected"}],
    )

    first = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake-005"})
    second = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake-duplicate"})
    loop = load_loop_state(docs)
    consumed = [item for item in loop["consumed_decisions"] if item["decision_id"] == "DEC-PV1-004-PRODUCT-001"]

    assert first["state"] == second["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert loop["pending_decision"]["run_id"] == "production-v1-20260824-005"
    assert len(consumed) == 1
    assert consumed[0]["semantics"] == "selected_completed"
    assert consumed[0]["run_id"] == "production-v1-20260824-004"
    assert consumed[0]["proposal_id"] == "PV1-EVO-008"
    assert consumed[0]["source_proposal_id"] == "EVO-004"
    assert consumed[0]["work_item_id"] == "PV1-004-BOOKSHELF-EVO-008"
    assert "PV1-EVO-008" in loop["implemented_exclusions"]
    assert "EVO-004" in loop["implemented_exclusions"]
    assert "PV1-004-BOOKSHELF-EVO-008" in loop["implemented_exclusions"]
    assert [item["run_id"] for item in loop["completed_run_observations"]].count("production-v1-20260824-004") == 1
    assert len(list(docs.glob("production-v1-run-005-state.json"))) == 1
    assert list(docs.glob("production-v1-run-006-state.json")) == []


def test_active_pending_run_backfills_prior_completed_consumption_without_duplicate_run(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-004-state.json", _complete_run_004())
    waiting = create_run(
        run_id="production-v1-20260824-005",
        run_type="existing-project",
        work_item_id="PV1-005-BOOKSHELF-EVO-009",
        repository="kyamada1928/BookShelf",
        product_id="bookshelf",
        proposal_id="PV1-EVO-009",
    )
    waiting = advance_run(waiting)
    waiting["pending_decision_context"] = {
        "decision_id": "DEC-PV1-005-PRODUCT-001",
        "run_id": waiting["run_id"],
        "source_run": waiting["run_id"],
        "work_item_id": waiting["work_item_id"],
        "proposal": {"proposal_id": "PV1-EVO-009", "source_proposal_id": "EVO-005"},
        "target": {"proposal_id": "PV1-EVO-009"},
    }
    _write_state(docs / "production-v1-run-005-state.json", waiting)
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": "DEC-PV1-004-PRODUCT-001", "source_run": "production-v1-20260824-004", "result": "selected"}],
    )
    _write_json(
        docs / "production-v1-continuous-loop-state.json",
        {
            "schema_version": 1,
            "state": "WAITING_PRODUCT_DECISION",
            "active_repository": "kyamada1928/BookShelf",
            "completed_run_observations": [
                {
                    "run_id": "production-v1-20260824-004",
                    "path": str(docs / "production-v1-run-004-state.json"),
                    "observed_at": "2026-09-05T02:52:49Z",
                }
            ],
            "consumed_decisions": [],
            "candidate_attempts": 1,
            "pending_decision": {
                "decision_id": "DEC-PV1-005-PRODUCT-001",
                "run_id": "production-v1-20260824-005",
                "proposal_id": "PV1-EVO-009",
                "source_proposal_id": "EVO-005",
                "work_item_id": "PV1-005-BOOKSHELF-EVO-009",
                "repository": "kyamada1928/BookShelf",
                "run_state_path": "production-v1-run-005-state.json",
                "pending_context_path": "production-v1-run-005-pending-decision-context.json",
                "current_pending_context_path": "production-v1-current-pending-decision-context.json",
                "prompt_path": "production-v1-run-005-product-decision-prompt.json",
                "telegram_send_state": "sent",
            },
            "rejected_decisions": [],
            "not_selected_proposal_ids": [],
            "implemented_exclusions": ["EVO-001", "PV1-EVO-007", "PV1-EVO-008"],
            "learning_context": None,
            "cooldown_reason": None,
            "block_reason": None,
            "updated_at": "2026-09-05T02:52:53Z",
        },
    )

    first = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "should-not-send"})
    second = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "should-not-send-again"})
    loop = load_loop_state(docs)
    consumed = [item for item in loop["consumed_decisions"] if item["decision_id"] == "DEC-PV1-004-PRODUCT-001"]

    assert first["state"] == second["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert loop["pending_decision"]["run_id"] == "production-v1-20260824-005"
    assert load_state(docs / "production-v1-run-005-state.json")["state"] == "WAITING_PRODUCT_DECISION"
    assert len(consumed) == 1
    assert consumed[0]["semantics"] == "selected_completed"
    assert consumed[0]["source_proposal_id"] == "EVO-004"
    assert "EVO-004" in loop["implemented_exclusions"]
    assert "PV1-EVO-008" in loop["implemented_exclusions"]
    assert "PV1-004-BOOKSHELF-EVO-008" in loop["implemented_exclusions"]
    assert len(list(docs.glob("production-v1-run-006-state.json"))) == 0
    assert len(list(docs.glob("production-v1-run-005-state.json"))) == 1


def test_complete_pending_reconciliation_fails_closed_on_stale_m9(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    run_004_path = _write_state(docs / "production-v1-run-004-state.json", _complete_run_004())
    _write_json(docs / "production-v1-run-004-pending-decision-context.json", load_state(run_004_path)["pending_decision_context"])
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": "DEC-PV1-004-PRODUCT-001", "source_run": "production-v1-20260824-004", "result": "selected"}],
    )
    _loop_with_pending_004(docs)

    result = continuous_loop_once(docs, evidence_root=tmp_path / "missing", sender=lambda _prompt: {"message_id": "fake-005"})

    assert result["state"] == LOOP_BLOCKED
    assert "M9/source evidence is insufficient" in result["block_reason"]
    assert load_loop_state(docs)["pending_decision"]["run_id"] == "production-v1-20260824-004"


def test_pending_decision_survives_telegram_failure(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())

    result = continuous_loop_once(docs, sender=lambda _prompt: (_ for _ in ()).throw(RuntimeError("telegram unavailable")))

    loop = load_loop_state(docs)
    assert result["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert loop["pending_decision"]["telegram_send_state"] == "failed_after_persistence"
    assert (docs / loop["pending_decision"]["run_state_path"]).exists()


def test_rejected_candidate_records_semantics_without_starting_implementation_and_budget(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake-1"})
    loop = load_loop_state(docs)
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": loop["pending_decision"]["decision_id"], "source_run": loop["pending_decision"]["run_id"], "result": "rejected"}],
    )

    result = continuous_loop_once(docs, max_candidate_attempts=1, sender=lambda _prompt: {"message_id": "fake-2"})

    assert result["state"] == LOOP_COOLDOWN
    loop = load_loop_state(docs)
    assert loop["rejected_decisions"][0]["semantics"] == "rejected"
    assert loop["pending_decision"] is None
    assert discover_active_runs(docs) == []


def test_approved_candidate_enters_existing_production_v1_path_without_authority_escalation(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake-1"})
    loop = load_loop_state(docs)
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": loop["pending_decision"]["decision_id"], "source_run": loop["pending_decision"]["run_id"], "result": "selected"}],
    )

    result = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake-2"})
    run = load_state(docs / loop["pending_decision"]["run_state_path"])

    assert result["state"] == "ACTIVE_RUN"
    assert run["state"] == "WAITING_FLEET_ACTIVE"
    assert run["authority"]["agent_ready_auto_added"] is False
    assert run["authority"]["target_repository_write_allowed"] is False


def test_continuous_loop_blocks_on_duplicate_active_run_or_insufficient_m9(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "a.json", advance_run(_existing_run("active-a")))
    _write_state(docs / "b.json", advance_run(_existing_run("active-b")))

    duplicate = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake"})
    assert duplicate["state"] == LOOP_BLOCKED

    isolated = tmp_path / "isolated-docs"
    _write_state(isolated / "production-v1-run-003-state.json", _complete_run())
    missing_m9 = continuous_loop_once(isolated, evidence_root=tmp_path / "missing", sender=lambda _prompt: {"message_id": "fake"})
    assert missing_m9["state"] == LOOP_BLOCKED


def test_fleet_registry_observation_does_not_mutate_registry(tmp_path):
    registry_path = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])
    before = registry_path.read_text(encoding="utf-8")

    load_fleet_status_observation("kyamada1928/BookShelf", registry_path=registry_path)

    assert registry_path.read_text(encoding="utf-8") == before


def test_waiting_fleet_active_auto_advances_only_with_trusted_active_evidence(tmp_path):
    run = _selected_run_003_like()
    run_path = _write_state(tmp_path / "state.json", run)
    blocked_registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="BLOCKED")])

    blocked = supervise_once_from_paths(run_path, fleet_registry_path=blocked_registry, root=tmp_path)
    assert blocked["run"]["state"] == "WAITING_FLEET_ACTIVE"

    _write_fleet_registry(blocked_registry, [_fleet_repository(state="ACTIVE")])
    active = supervise_once_from_paths(run_path, fleet_registry_path=blocked_registry, root=tmp_path)

    assert active["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert active["run"]["last_observed_external_state"]["fleet_status"] == "ACTIVE"
    assert active["run"]["authority"]["agent_ready_auto_added"] is False
    assert active["run"]["authority"]["implementation_write_approved"] is False


def test_fleet_active_prepares_required_issue_artifacts_before_agent_ready_gate(tmp_path):
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", _selected_run_003_like())
    registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])

    result = supervise_once_from_paths(run_path, fleet_registry_path=registry, root=tmp_path)

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["run"]["pending_gate"]["gate"] == "agent_ready_confirmation"
    refs = result["run"]["artifact_refs"]
    assert refs == {
        "common_handoff": "state:run-artifacts/bookshelf/production-v1-20260824-003/common-handoff.json",
        "issue_draft": "state:run-artifacts/bookshelf/production-v1-20260824-003/issue-draft.json",
        "issue_preview": "state:run-artifacts/bookshelf/production-v1-20260824-003/issue-preview.md",
    }
    for rel in refs.values():
        assert _artifact(tmp_path, rel, run_path.parent).exists()
        assert rel in result["run"]["source_artifact_refs"]
    assert not list((tmp_path / "docs").glob("production-v1-run-003-*-*.json"))
    draft = json.loads(_artifact(tmp_path, refs["issue_draft"], run_path.parent).read_text(encoding="utf-8"))
    assert draft["mutation_performed"] is False
    assert draft["repository"] == "kyamada1928/BookShelf"
    assert "agent:ready" not in draft["labels"]
    assert "random_key-based public shelf retrieval" in _artifact(tmp_path, refs["issue_preview"], run_path.parent).read_text(encoding="utf-8")


def test_continuous_loop_selected_run_prepares_artifacts_before_handoff_ready(tmp_path):
    run = advance_run(_existing_run())
    run["pending_decision_context"] = _selected_run_003_like()["pending_decision_context"]
    run["pending_decision_context"]["decision_id"] = "DEC-1"
    run["pending_decision_context"]["run_id"] = run["run_id"]
    run["pending_decision_context"]["source_run"] = run["run_id"]
    run["pending_decision_context"]["work_item_id"] = run["work_item_id"]
    run["pending_decision_context"]["proposal"]["proposal_id"] = run["proposal_id"]
    result = supervise_once(
        run,
        {"product_decisions": [{"decision_id": "DEC-1", "result": "selected", "source_run": run["run_id"]}], "fleet_status": "ACTIVE"},
        root=tmp_path,
    )

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    refs = result["run"]["artifact_refs"]
    assert _artifact(tmp_path, refs["common_handoff"]).exists()
    assert _artifact(tmp_path, refs["issue_draft"]).exists()
    assert _artifact(tmp_path, refs["issue_preview"]).exists()
    assert refs["common_handoff"] in result["run"]["source_artifact_refs"]


def test_artifact_validation_failure_fails_closed_before_issue_draft_ready(tmp_path):
    run = _selected_run_003_like()
    run["pending_decision_context"]["proposal"]["risks"] = []
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", run)
    registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])

    with pytest.raises(SupervisorError, match="required artifact preparation failed"):
        supervise_once_from_paths(run_path, fleet_registry_path=registry, root=tmp_path)

    persisted = json.loads(run_path.read_text(encoding="utf-8"))
    assert persisted["state"] == "WAITING_FLEET_ACTIVE"
    assert not (run_path.parent / "run-artifacts").exists()


def test_missing_artifacts_cannot_enter_issue_draft_ready_from_fleet_active(tmp_path):
    run = _selected_run_003_like()
    run["state"] = "FLEET_ACTIVE"
    run["last_observed_external_state"]["fleet_status"] = "ACTIVE"
    assert run["state"] == "FLEET_ACTIVE"
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", run)

    result = supervise_once_from_paths(
        run_path,
        observations_file=_write_json(tmp_path / "observations.json", {"fleet_status": "ACTIVE"}),
        fleet_registry_path=tmp_path / "missing-registry.json",
        root=tmp_path,
    )

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert _artifact(tmp_path, result["run"]["artifact_refs"]["common_handoff"], run_path.parent).exists()


def test_missing_artifacts_cannot_enter_agent_ready_confirmation_from_issue_draft_ready(tmp_path):
    run = _selected_run_003_like()
    run["last_observed_external_state"]["fleet_status"] = "ACTIVE"
    run = advance_run(run)
    run["state"] = "ISSUE_DRAFT_READY"
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", run)

    result = supervise_once_from_paths(
        run_path,
        observations_file=_write_json(tmp_path / "observations.json", {"fleet_status": "ACTIVE"}),
        fleet_registry_path=tmp_path / "missing-registry.json",
        root=tmp_path,
    )

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert _artifact(tmp_path, result["run"]["artifact_refs"]["issue_draft"], run_path.parent).exists()


def test_reconcile_repairs_waiting_agent_ready_run_without_duplicate_run_or_live_issue(tmp_path, monkeypatch):
    calls = []

    def fake_create(handoff, *, dry_run=False, **_kwargs):
        calls.append(dry_run)
        from scripts.github_issue_adapter import draft_github_issue

        return {**draft_github_issue(handoff), "mutation_performed": False}

    monkeypatch.setattr(production_v1_supervisor, "create_github_issue", fake_create)
    run = _selected_run_003_like()
    run["last_observed_external_state"]["fleet_status"] = "ACTIVE"
    run = advance_run(run)
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", run)

    result = supervise_once_from_paths(
        run_path,
        observations_file=_write_json(tmp_path / "observations.json", {"fleet_status": "ACTIVE"}),
        fleet_registry_path=tmp_path / "missing-registry.json",
        github_issue_loader=lambda _run: {"github_issues": []},
        root=tmp_path,
    )

    assert result["run"]["run_id"] == "production-v1-20260824-003"
    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["run"]["authority"]["github_issue_auto_created"] is False
    assert calls and all(call is True for call in calls)
    assert sorted(path.name for path in (tmp_path / "docs").glob("production-v1-run-003-*")) == ["production-v1-run-003-state.json"]
    artifacts = run_path.parent / "run-artifacts" / "bookshelf" / "production-v1-20260824-003"
    assert sorted(path.name for path in artifacts.iterdir()) == ["common-handoff.json", "issue-draft.json", "issue-preview.md"]


def test_artifact_preparation_is_idempotent_on_restart(tmp_path):
    run_path = _write_state(tmp_path / "docs/production-v1-run-003-state.json", _selected_run_003_like())
    registry = _write_fleet_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state="ACTIVE")])

    first = supervise_once_from_paths(run_path, fleet_registry_path=registry, root=tmp_path)["run"]
    before = {name: _artifact(tmp_path, rel, run_path.parent).read_text(encoding="utf-8") for name, rel in first["artifact_refs"].items()}
    second = supervise_once_from_paths(
        run_path,
        fleet_registry_path=registry,
        github_issue_loader=lambda _run: {"github_issues": []},
        root=tmp_path,
    )["run"]

    assert second["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert second["artifact_refs"] == first["artifact_refs"]
    assert {name: _artifact(tmp_path, rel, run_path.parent).read_text(encoding="utf-8") for name, rel in second["artifact_refs"].items()} == before
    assert len(second["transitions"]) == len(first["transitions"])


def test_contradictory_state_fails_closed():
    run = advance_run(_existing_run(), decisions={"product": "selected", "agent_ready": "approved"}, observations={"fleet_status": "ACTIVE", "pull_request": {"number": 30, "state": "OPEN"}})

    with pytest.raises(SupervisorError, match="contradictory"):
        supervise_once(run, {"merge_approval": {"approved": True, "pr_number": 31}})


def test_human_authority_is_not_widened():
    run = advance_run(_existing_run())
    result = supervise_once(run, {"github_issues": [], "koki_agent_kit": {"write_approval": "approved"}, "merge_approval": {"approved": True}})

    assert result["run"]["state"] == "WAITING_PRODUCT_DECISION"
    assert result["run"]["authority"]["agent_ready_auto_added"] is False
    assert result["run"]["authority"]["implementation_write_approved"] is False
    assert result["run"]["authority"]["auto_merge_allowed"] is False


def test_supervisor_status_payload(tmp_path):
    path = _write_state(tmp_path / "state.json", advance_run(_existing_run()))

    status = supervisor_status(tmp_path, run_id="production-v1-test-001", pid_file=tmp_path / "supervisor.pid", launch_agent_running=False)

    assert status["supervisor"] == "stopped"
    assert status["active_run_id"] == "production-v1-test-001"
    assert status["state"] == "WAITING_PRODUCT_DECISION"
    assert status["state_file"] == str(path)


def test_status_reports_unusable_launch_agent_as_unhealthy(tmp_path):
    status = supervisor_status(
        tmp_path,
        pid_file=tmp_path / "missing.pid",
        launch_agent_running=True,
        launch_agent_details={"state": "running", "last_exit_code": 1, "pid": None},
    )

    assert status["supervisor"] == "unhealthy"
    assert status["health_reason"] == "launch_agent_running_without_matching_supervisor_pid"


def test_run_loop_first_no_active_run_poll_executes(monkeypatch, tmp_path):
    calls = []

    class Args:
        state_dir = tmp_path / "docs"
        run_id = None
        pid_file = tmp_path / "supervisor.pid"
        interval_seconds = 60
        observations_file = None
        decision_log = tmp_path / "docs/m8-telegram-product-decisions-log.json"
        fleet_registry = tmp_path / "fleet-registry.json"
        agent_kit_state_root = tmp_path / "agent-kit"

    def fake_loop(state_dir, *, sender, **_kwargs):
        calls.append((state_dir, sender))
        raise KeyboardInterrupt

    monkeypatch.setattr(production_v1_supervisor, "continuous_loop_once", fake_loop)
    monkeypatch.setattr(production_v1_supervisor, "build_continuous_loop_sender", lambda: "real-sender")

    with pytest.raises(KeyboardInterrupt):
        production_v1_supervisor._run_loop(Args())

    assert calls == [(Args.state_dir, "real-sender")]


def test_historical_replay_run_001_and_run_002_no_external_mutations(tmp_path):
    _seed_feedback_docs(tmp_path)
    shutil.copy(ROOT / "docs/production-v1-run-002-state.json", tmp_path / "docs/production-v1-run-002-state.json")
    replay = replay_historical_runs(tmp_path)

    assert replay["run_001"]["state"] == "COMPLETE"
    assert replay["run_002"]["state"] == "COMPLETE"
    assert replay["external_mutations"] == []
    assert replay["run_001"]["manual_codex_resume_required_with_supervisor"] is False
    assert replay["run_002"]["manual_codex_reconcile_required_with_supervisor"] is False


def test_cli_status_runs_without_import_error(tmp_path, capsys):
    original = production_v1_supervisor._launch_agent_running
    production_v1_supervisor._launch_agent_running = lambda: False
    try:
        assert production_v1_supervisor.main(["status", "--state-dir", str(tmp_path), "--pid-file", str(tmp_path / "supervisor.pid")]) == 0
    finally:
        production_v1_supervisor._launch_agent_running = original

    output = json.loads(capsys.readouterr().out)
    assert output["supervisor"] == "stopped"
    assert output["active_run_id"] is None


def _complete_run_005():
    run = _complete_run(
        run_id="production-v1-20260824-005",
        proposal_id="PV1-EVO-009",
        work_item_id="PV1-005-BOOKSHELF-EVO-009",
    )
    run["pending_decision_context"]["decision_id"] = "DEC-PV1-005-PRODUCT-001"
    run["pending_decision_context"]["run_id"] = run["run_id"]
    run["pending_decision_context"]["source_run"] = run["run_id"]
    run["pending_decision_context"]["work_item_id"] = run["work_item_id"]
    run["pending_decision_context"]["completed_source_run"] = "production-v1-20260824-004"
    run["pending_decision_context"]["proposal"]["proposal_id"] = run["proposal_id"]
    run["pending_decision_context"]["proposal"]["source_proposal_id"] = "EVO-005"
    run["pending_decision_context"]["target"]["proposal_id"] = run["proposal_id"]
    run["feedback"] = {
        "m9_feedback_connected": True,
        "mode": "local_replay",
        "normalized_outcome_count": 12,
        "portfolio_product_count": 4,
    }
    return run


def _waiting_agent_ready_duplicate_006():
    run = create_run(
        run_id="production-v1-20260824-006",
        run_type="existing-project",
        work_item_id="PV1-006-BOOKSHELF-EVO-010",
        repository="kyamada1928/BookShelf",
        product_id="bookshelf",
        proposal_id="PV1-EVO-010",
    )
    run = advance_run(run)
    run["pending_decision_context"] = {
        "decision_id": "DEC-PV1-006-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "completed_source_run": "production-v1-20260824-005",
        "work_item_id": run["work_item_id"],
        "proposal": {
            "proposal_id": "PV1-EVO-010",
            "source_proposal_id": "EVO-005",
            "problem_opportunity": "5-book shelf UI is not fully supported",
            "proposed_change": "Review the shelf creation and display surfaces for five-book shelf compatibility and define the smallest consistent UI path.",
            "title": "Improve BookShelf: 5-book shelf UI is not fully supported",
        },
        "target": {"proposal_id": "PV1-EVO-010"},
    }
    run = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})
    run["last_trusted_event"] = {
        "decision_id": "DEC-PV1-006-PRODUCT-001",
        "kind": "product_decision",
        "result": "selected",
    }
    return run


def test_selected_pre_issue_duplicate_terminals_without_complete_and_prepares_next_run_once(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-005-state.json", _complete_run_005())
    _write_state(docs / "production-v1-run-006-state.json", _waiting_agent_ready_duplicate_006())
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [
            {"decision_id": "DEC-PV1-005-PRODUCT-001", "source_run": "production-v1-20260824-005", "result": "selected"},
            {"decision_id": "DEC-PV1-006-PRODUCT-001", "source_run": "production-v1-20260824-006", "result": "selected"},
        ],
    )
    _write_json(
        docs / "production-v1-continuous-loop-state.json",
        {
            "schema_version": 1,
            "state": "ACTIVE_RUN",
            "active_repository": "kyamada1928/BookShelf",
            "completed_run_observations": [
                {
                    "run_id": "production-v1-20260824-005",
                    "path": str(docs / "production-v1-run-005-state.json"),
                    "observed_at": "2026-09-05T02:52:49Z",
                }
            ],
            "consumed_decisions": [
                {
                    "decision_id": "DEC-PV1-005-PRODUCT-001",
                    "proposal_id": "PV1-EVO-009",
                    "recorded_at": "2026-09-05T03:26:49Z",
                    "run_id": "production-v1-20260824-005",
                    "semantics": "selected_completed",
                    "source_proposal_id": "EVO-005",
                    "work_item_id": "PV1-005-BOOKSHELF-EVO-009",
                }
            ],
            "candidate_attempts": 2,
            "pending_decision": None,
            "rejected_decisions": [],
            "not_implemented_decisions": [],
            "not_selected_proposal_ids": [],
            "implemented_exclusions": ["EVO-001", "EVO-003", "EVO-004", "PV1-EVO-005", "PV1-EVO-006", "PV1-EVO-007", "PV1-EVO-008"],
            "learning_context": None,
            "cooldown_reason": None,
            "block_reason": None,
            "updated_at": "2026-09-05T03:26:49Z",
        },
    )

    appended = append_pre_implementation_review(
        docs,
        {
            "decision_id": "DEC-PV1-006-PRODUCT-001",
            "run_id": "production-v1-20260824-006",
            "source_run": "production-v1-20260824-006",
            "result": "duplicate",
            "product_result": "selected",
            "duplicate_of": {
                "run_id": "production-v1-20260824-005",
                "proposal_id": "PV1-EVO-009",
                "source_proposal_id": "EVO-005",
                "work_item_id": "PV1-005-BOOKSHELF-EVO-009",
            },
        },
    )
    replayed = append_pre_implementation_review(
        docs,
        {
            "decision_id": "DEC-PV1-006-PRODUCT-001",
            "run_id": "production-v1-20260824-006",
            "source_run": "production-v1-20260824-006",
            "result": "duplicate",
            "product_result": "selected",
            "duplicate_of": {
                "run_id": "production-v1-20260824-005",
                "proposal_id": "PV1-EVO-009",
                "source_proposal_id": "EVO-005",
                "work_item_id": "PV1-005-BOOKSHELF-EVO-009",
            },
        },
    )

    sent = []
    first = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-007"})
    second = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "should-not-send-again"})
    loop = load_loop_state(docs)
    run_005 = load_state(docs / "production-v1-run-005-state.json")
    run_006 = load_state(docs / "production-v1-run-006-state.json")
    run_007 = load_state(docs / "production-v1-run-007-state.json")
    completed_ids = [item["decision_id"] for item in loop["consumed_decisions"] if item.get("semantics") == "selected_completed"]
    not_implemented = [item for item in loop["not_implemented_decisions"] if item["run_id"] == "production-v1-20260824-006"]

    assert appended["append_status"] == "appended"
    assert replayed["append_status"] == "replayed"
    assert first["state"] == second["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert run_005["state"] == "COMPLETE"
    assert run_006["state"] == "BLOCKED"
    assert run_006["state"] != "COMPLETE"
    assert run_006["human_decisions"]["product"] == "selected"
    assert run_006["human_decisions"]["pre_implementation_review"] == "duplicate"
    assert "agent_ready" not in run_006["human_decisions"]
    assert run_006["authority"]["github_issue_auto_created"] is False
    assert run_006["last_trusted_event"]["kind"] == "pre_implementation_review"
    assert run_006["last_trusted_event"]["result"] == "duplicate"
    assert run_006["last_trusted_event"]["product_result"] == "selected"
    assert run_006["last_trusted_event"]["decision_id"] == "DEC-PV1-006-PRODUCT-001"
    assert json.loads((docs / "m8-telegram-product-decisions-log.json").read_text(encoding="utf-8"))[-1]["result"] == "selected"
    assert len(not_implemented) == 1
    assert not_implemented[0]["semantics"] == "duplicate_stale_not_implemented"
    assert not_implemented[0]["product_result"] == "selected"
    assert not_implemented[0]["source_proposal_id"] == "EVO-005"
    assert not_implemented[0]["duplicate_of"]["run_id"] == "production-v1-20260824-005"
    assert "DEC-PV1-006-PRODUCT-001" not in completed_ids
    assert completed_ids == ["DEC-PV1-005-PRODUCT-001"]
    assert "EVO-005" in loop["implemented_exclusions"]
    assert "PV1-EVO-009" in loop["implemented_exclusions"]
    assert "PV1-005-BOOKSHELF-EVO-009" in loop["implemented_exclusions"]
    assert "PV1-EVO-010" in loop["implemented_exclusions"]
    assert "PV1-006-BOOKSHELF-EVO-010" in loop["implemented_exclusions"]
    assert loop["pending_decision"]["run_id"] == "production-v1-20260824-007"
    assert run_007["state"] == "WAITING_PRODUCT_DECISION"
    assert run_007["proposal_id"] != "PV1-EVO-010"
    assert loop["pending_decision"]["source_proposal_id"] != "EVO-005"
    assert "5-book" not in (run_007.get("pending_decision_context") or {}).get("proposal", {}).get("problem_opportunity", "").lower()
    assert len(list(docs.glob("production-v1-run-007-state.json"))) == 1
    assert len(list(docs.glob("production-v1-run-008-state.json"))) == 0
    assert len(sent) == 1
    assert discover_active_runs(docs) == [
        {"path": str(docs / "production-v1-run-007-state.json"), "run_id": "production-v1-20260824-007", "state": "WAITING_PRODUCT_DECISION"}
    ]


def test_append_pre_implementation_review_fails_closed_after_github_issue(tmp_path):
    docs = tmp_path / "docs"
    waiting = _waiting_agent_ready_duplicate_006()
    waiting["external_identities"]["github_issue_number"] = 99
    _write_state(docs / "production-v1-run-006-state.json", waiting)

    with pytest.raises(ContinuousLoopError, match="GitHub Issue"):
        append_pre_implementation_review(
            docs,
            {
                "decision_id": "DEC-PV1-006-PRODUCT-001",
                "run_id": "production-v1-20260824-006",
                "source_run": "production-v1-20260824-006",
                "result": "duplicate",
                "product_result": "selected",
            },
        )


def _complete_run_007():
    run = _complete_run(
        run_id="production-v1-20260824-007",
        proposal_id="PV1-EVO-011",
        work_item_id="PV1-007-BOOKSHELF-EVO-011",
    )
    run["pending_decision_context"]["decision_id"] = "DEC-PV1-007-PRODUCT-001"
    run["pending_decision_context"]["run_id"] = run["run_id"]
    run["pending_decision_context"]["source_run"] = run["run_id"]
    run["pending_decision_context"]["work_item_id"] = run["work_item_id"]
    run["pending_decision_context"]["completed_source_run"] = "production-v1-20260824-005"
    run["pending_decision_context"]["proposal"]["proposal_id"] = run["proposal_id"]
    run["pending_decision_context"]["proposal"]["source_proposal_id"] = "EVO-006"
    run["pending_decision_context"]["target"]["proposal_id"] = run["proposal_id"]
    run["updated_at"] = "2026-09-05T10:09:26Z"
    run["feedback"] = {
        "m9_feedback_connected": True,
        "mode": "local_replay",
        "normalized_outcome_count": 13,
        "portfolio_product_count": 4,
    }
    return run


def _blocked_duplicate_006():
    return advance_run(_waiting_agent_ready_duplicate_006(), decisions={"pre_implementation_review": "duplicate"})


def test_stale_max_attempts_after_new_complete_starts_fresh_cycle_once(tmp_path):
    docs = tmp_path / "docs"
    complete = _complete_run()
    complete["updated_at"] = "2026-09-05T10:09:26Z"
    _write_state(docs / "production-v1-run-003-state.json", complete)
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": "DEC-PV1-003-PRODUCT-001", "source_run": "production-v1-20260824-003", "result": "selected"}],
    )
    _write_json(
        docs / "production-v1-continuous-loop-state.json",
        {
            "schema_version": 1,
            "state": "COOLDOWN",
            "active_repository": "kyamada1928/BookShelf",
            "completed_run_observations": [
                {
                    "run_id": "production-v1-20260824-003",
                    "path": str(docs / "production-v1-run-003-state.json"),
                    "observed_at": "2026-09-05T10:09:26Z",
                }
            ],
            "consumed_decisions": [
                {
                    "decision_id": "DEC-PV1-003-PRODUCT-001",
                    "proposal_id": "PV1-EVO-007",
                    "recorded_at": "2026-09-05T10:09:26Z",
                    "run_id": "production-v1-20260824-003",
                    "semantics": "selected_completed",
                    "source_proposal_id": "EVO-003",
                    "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
                }
            ],
            "candidate_attempts": 3,
            "pending_decision": None,
            "rejected_decisions": [],
            "not_implemented_decisions": [
                {
                    "decision_id": "DEC-PV1-006-PRODUCT-001",
                    "run_id": "production-v1-20260824-006",
                    "proposal_id": "PV1-EVO-010",
                    "source_proposal_id": "EVO-005",
                    "work_item_id": "PV1-006-BOOKSHELF-EVO-010",
                    "semantics": "duplicate_stale_not_implemented",
                    "product_result": "selected",
                    "duplicate_of": {
                        "run_id": "production-v1-20260824-005",
                        "proposal_id": "PV1-EVO-009",
                        "source_proposal_id": "EVO-005",
                        "work_item_id": "PV1-005-BOOKSHELF-EVO-009",
                    },
                    "recorded_at": "2026-09-05T05:43:04Z",
                }
            ],
            "not_selected_proposal_ids": [],
            "implemented_exclusions": ["EVO-001", "EVO-003", "PV1-EVO-005", "PV1-EVO-006", "PV1-EVO-007", "PV1-003-BOOKSHELF-EVO-007"],
            "learning_context": None,
            "cooldown_reason": "max candidate attempts reached",
            "block_reason": None,
            "updated_at": "2026-09-05T10:22:27Z",
        },
    )

    sent = []
    first = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "fake-004"})
    second = continuous_loop_once(docs, sender=lambda prompt: sent.append(prompt) or {"message_id": "should-not-send-again"})
    loop = load_loop_state(docs)
    next_run = load_state(docs / loop["pending_decision"]["run_state_path"])

    assert first["state"] == second["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert first["state"] != LOOP_COOLDOWN
    assert load_state(docs / "production-v1-run-003-state.json")["state"] == "COMPLETE"
    assert loop["not_implemented_decisions"][0]["semantics"] == "duplicate_stale_not_implemented"
    assert loop["candidate_attempts"] == 1
    assert loop["candidate_cycle_source_run"] == "production-v1-20260824-003"
    assert loop["cooldown_reason"] is None
    assert loop["pending_decision"]["run_id"] == next_run["run_id"] == "production-v1-20260824-004"
    assert next_run["state"] == "WAITING_PRODUCT_DECISION"
    assert loop["pending_decision"]["source_proposal_id"] not in {"EVO-003"}
    assert "EVO-003" in loop["implemented_exclusions"]
    assert "PV1-EVO-007" in loop["implemented_exclusions"]
    assert len(list(docs.glob("production-v1-run-004-state.json"))) == 1
    assert len(list(docs.glob("production-v1-run-005-state.json"))) == 0
    assert len(sent) == 1


def test_same_cycle_max_attempts_cooldown_survives_restart(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "fake-1"})
    loop = load_loop_state(docs)
    pending_run = loop["pending_decision"]["run_id"]
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": loop["pending_decision"]["decision_id"], "source_run": pending_run, "result": "rejected"}],
    )

    first = continuous_loop_once(docs, max_candidate_attempts=1, sender=lambda _prompt: {"message_id": "fake-2"})
    second = continuous_loop_once(docs, max_candidate_attempts=1, sender=lambda _prompt: {"message_id": "fake-3"})
    loop = load_loop_state(docs)

    assert first["state"] == second["state"] == LOOP_COOLDOWN
    assert loop["candidate_attempts"] == 1
    assert loop["cooldown_reason"] == "max candidate attempts reached"
    assert loop["pending_decision"] is None
    assert loop["rejected_decisions"][0]["semantics"] == "rejected"
    assert len(list(docs.glob(f"production-v1-run-*-state.json"))) == 2
    assert discover_active_runs(docs) == []


def test_stale_cooldown_after_complete_does_not_mask_exhausted_candidates(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-007-state.json", _complete_run_007())
    _write_state(docs / "production-v1-run-006-state.json", _blocked_duplicate_006())
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": "DEC-PV1-007-PRODUCT-001", "source_run": "production-v1-20260824-007", "result": "selected"}],
    )
    _write_json(
        docs / "production-v1-continuous-loop-state.json",
        {
            "schema_version": 1,
            "state": "COOLDOWN",
            "active_repository": "kyamada1928/BookShelf",
            "completed_run_observations": [
                {
                    "run_id": "production-v1-20260824-007",
                    "path": str(docs / "production-v1-run-007-state.json"),
                    "observed_at": "2026-09-05T10:09:26Z",
                }
            ],
            "consumed_decisions": [
                {
                    "decision_id": "DEC-PV1-007-PRODUCT-001",
                    "proposal_id": "PV1-EVO-011",
                    "recorded_at": "2026-09-05T10:09:26Z",
                    "run_id": "production-v1-20260824-007",
                    "semantics": "selected_completed",
                    "source_proposal_id": "EVO-006",
                    "work_item_id": "PV1-007-BOOKSHELF-EVO-011",
                }
            ],
            "candidate_attempts": 3,
            "pending_decision": None,
            "rejected_decisions": [],
            "not_implemented_decisions": [
                {
                    "decision_id": "DEC-PV1-006-PRODUCT-001",
                    "run_id": "production-v1-20260824-006",
                    "proposal_id": "PV1-EVO-010",
                    "source_proposal_id": "EVO-005",
                    "work_item_id": "PV1-006-BOOKSHELF-EVO-010",
                    "semantics": "duplicate_stale_not_implemented",
                    "product_result": "selected",
                }
            ],
            "not_selected_proposal_ids": [],
            "implemented_exclusions": ["EVO-001", "EVO-003", "EVO-004", "EVO-005", "EVO-006", "PV1-EVO-005", "PV1-EVO-006", "PV1-EVO-007", "PV1-EVO-008", "PV1-EVO-009", "PV1-EVO-011"],
            "learning_context": None,
            "cooldown_reason": "max candidate attempts reached",
            "block_reason": None,
            "updated_at": "2026-09-05T10:22:27Z",
        },
    )

    result = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "should-not-send"})
    loop = load_loop_state(docs)

    assert result["state"] == LOOP_BLOCKED
    assert result["state"] != LOOP_COOLDOWN
    assert "no source-backed eligible candidate remains" in result["block_reason"]
    assert loop["candidate_attempts"] == 0
    assert loop["candidate_cycle_source_run"] == "production-v1-20260824-007"
    assert loop["not_implemented_decisions"][0]["semantics"] == "duplicate_stale_not_implemented"
    assert load_state(docs / "production-v1-run-006-state.json")["state"] == "BLOCKED"
    assert len(list(docs.glob("production-v1-run-008-state.json"))) == 0
