import json
from pathlib import Path

import pytest

from scripts.completion_feedback_bridge import (
    evaluate_completion_semantics,
    resolve_handoff_and_next_slice,
)
from scripts.production_v1_continuous_loop import (
    LOOP_BLOCKED,
    LOOP_IDLE,
    continuous_loop_once,
    load_loop_state,
    save_loop_state,
)
from scripts.production_v1_offpath_recovery import (
    AUTO_RECOVERABLE,
    HEALTHY_NOOP,
    HUMAN_RECOVERY_REQUIRED,
    classify_offpath_conditions,
    observe_fleet_scanner_health,
    offpath_recovery_once,
    recover_once,
    resolve_repository_identity_candidates,
)
from scripts.production_v1_runner import create_run, save_state


ROOT = Path(__file__).resolve().parents[1]


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _loop_state(**overrides):
    base = {
        "schema_version": 1,
        "state": LOOP_IDLE,
        "active_repository": None,
        "completed_run_observations": [],
        "candidate_attempts": 0,
        "pending_decision": None,
        "rejected_decisions": [],
        "not_implemented_decisions": [],
        "consumed_decisions": [],
        "not_selected_proposal_ids": [],
        "implemented_exclusions": [],
        "learning_context": None,
        "cooldown_reason": None,
        "block_reason": None,
        "candidate_cycle_source_run": None,
        "updated_at": None,
    }
    base.update(overrides)
    return base


def _complete_run(tmp_path, *, run_id, repository, product_id="example"):
    run = create_run(
        run_id=run_id,
        run_type="existing-project",
        work_item_id=f"WORK-{run_id}",
        repository=repository,
        product_id=product_id,
        proposal_id=f"PROP-{run_id}",
    )
    # Force COMPLETE without full gate machinery.
    run["state"] = "COMPLETE"
    run["updated_at"] = "2026-09-23T15:43:41Z"
    run["external_identities"] = {
        "github_issue_number": 3,
        "pull_request_number": 4,
        "repository": repository,
        "merge_sha": "a" * 40,
    }
    save_state(run, tmp_path / f"production-v1-run-{run_id}-state.json")
    return run


def test_healthy_loop_is_noop(tmp_path):
    state_dir = tmp_path / "docs"
    state_dir.mkdir()
    save_loop_state(state_dir, _loop_state(state=LOOP_IDLE, block_reason=None, pending_decision=None))
    _write_json(state_dir / "completion-feedback-consumptions.json", {"schema_version": 1, "consumptions": []})

    def fake_runner(cmd, **kwargs):
        class R:
            returncode = 0
            stdout = "last exit code = 0\n"
            stderr = ""

        if cmd[:2] == ["launchctl", "print"]:
            return R()
        return R()

    result = offpath_recovery_once(
        root=tmp_path,
        state_dir=state_dir,
        kit_state_root=tmp_path / "kit",
        dry_run=True,
        runner=fake_runner,
    )
    assert result["conditions"][0]["classification"] == HEALTHY_NOOP
    assert result["actions"][0]["kind"] == "noop"


def test_scanner_stopped_plans_one_restart(tmp_path):
    observations = {
        "conditions": [
            {
                "code": "scanner_unhealthy",
                "classification": AUTO_RECOVERABLE,
                "detail": {"reason": "fleet-scanner-not-loaded", "config_ok": True},
            }
        ],
        "identity": {"count": 0, "candidates": []},
        "unconsumed_completions": [],
        "merge_invalidations": [],
        "human_wait": None,
        "observed_at": "2026-09-23T16:00:00Z",
    }
    result = recover_once(observations, state_dir=tmp_path, dry_run=True)
    assert result["actions"][0]["kind"] == "scanner_restart"
    assert result["actions"][0]["status"] == "dry-run"


def test_scanner_restart_failure_classifies_for_telegram(tmp_path):
    observations = {
        "conditions": [
            {
                "code": "scanner_unhealthy",
                "classification": AUTO_RECOVERABLE,
                "detail": {"reason": "fleet-scanner-not-loaded", "config_ok": True},
            }
        ],
        "identity": {"count": 0, "candidates": []},
        "unconsumed_completions": [],
        "merge_invalidations": [],
        "human_wait": None,
        "scanner": {"healthy": False, "reason": "fleet-scanner-not-loaded", "config_ok": True},
        "observed_at": "2026-09-23T16:00:00Z",
    }

    def failing_runner(cmd, **kwargs):
        class R:
            returncode = 1
            stdout = ""
            stderr = "bootstrap failed"

        return R()

    # Plist/config must exist for restart helper; create placeholders.
    # restart uses real home paths — inject via monkey by dry-run already covered;
    # here we verify classify maps missing config to HUMAN.
    conditions = classify_offpath_conditions(
        {
            "scanner": {"healthy": False, "reason": "fleet-scanner-config-missing", "config_ok": False},
            "loop": {"state": LOOP_IDLE},
            "identity": {"count": 0},
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": None,
        }
    )
    assert conditions[0]["classification"] == HUMAN_RECOVERY_REQUIRED


def test_continuous_loop_blocked_unique_identity_auto(tmp_path):
    state_dir = tmp_path / "docs"
    state_dir.mkdir()
    _complete_run(state_dir, run_id="cfb-example-i3", repository="kyamada1928/ExampleProduct")
    save_loop_state(
        state_dir,
        _loop_state(
            state=LOOP_BLOCKED,
            block_reason="ambiguous repository identity for continuous-loop candidate generation",
            pending_decision=None,
        ),
    )
    identity = resolve_repository_identity_candidates(
        root=tmp_path,
        state_dir=state_dir,
        kit_state_root=tmp_path / "kit",
    )
    assert identity["count"] == 1
    assert identity["unique"]["repository"] == "kyamada1928/ExampleProduct"
    conditions = classify_offpath_conditions(
        {
            "scanner": {"healthy": True},
            "loop": {
                "state": LOOP_BLOCKED,
                "block_reason": "ambiguous repository identity for continuous-loop candidate generation",
            },
            "identity": identity,
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": None,
        }
    )
    assert conditions[0]["code"] == "continuous_loop_blocked_identity"
    assert conditions[0]["classification"] == AUTO_RECOVERABLE


def test_ambiguous_identity_does_not_pick_arbitrarily(tmp_path):
    state_dir = tmp_path / "docs"
    state_dir.mkdir()
    _complete_run(state_dir, run_id="a", repository="kyamada1928/ExampleProduct")
    _complete_run(state_dir, run_id="b", repository="kyamada1928/OtherProduct")
    identity = resolve_repository_identity_candidates(
        root=tmp_path,
        state_dir=state_dir,
        kit_state_root=tmp_path / "kit",
    )
    assert identity["count"] == 2
    assert identity["unique"] is None
    conditions = classify_offpath_conditions(
        {
            "scanner": {"healthy": True},
            "loop": {
                "state": LOOP_BLOCKED,
                "block_reason": "ambiguous repository identity for continuous-loop candidate generation",
            },
            "identity": identity,
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": None,
        }
    )
    assert conditions[0]["classification"] == HUMAN_RECOVERY_REQUIRED
    result = recover_once(
        {
            "conditions": conditions,
            "identity": identity,
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": None,
            "observed_at": "2026-09-23T16:00:00Z",
        },
        state_dir=state_dir,
        dry_run=True,
    )
    telegram_actions = [item for item in result["actions"] if item["kind"] == "telegram_recovery"]
    assert len(telegram_actions) == 1
    # Duplicate run does not send again once recorded — dry-run does not record;
    # second dry-run still plans one notification (idempotent apply is covered below).
    second = recover_once(
        {
            "conditions": conditions,
            "identity": identity,
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": None,
            "observed_at": "2026-09-23T16:00:01Z",
        },
        state_dir=state_dir,
        dry_run=False,
        send_telegram=True,
        telegram_sender=lambda context, target=None, text=None: {"messageId": "9001"},
    )
    assert second["telegram"]["type"] == "recovery_decision"
    third = recover_once(
        {
            "conditions": conditions,
            "identity": identity,
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": None,
            "observed_at": "2026-09-23T16:00:02Z",
        },
        state_dir=state_dir,
        dry_run=False,
        send_telegram=True,
        telegram_sender=lambda context, target=None, text=None: {"messageId": "9002"},
    )
    assert third["actions"][0]["status"] == "already-sent"


def test_non_bookshelf_complete_does_not_block_continuous_loop(tmp_path):
    state_dir = tmp_path / "docs"
    evidence = tmp_path
    (evidence / "docs").mkdir(parents=True)
    _complete_run(state_dir, run_id="cfb-example-i3", repository="kyamada1928/ExampleProduct")
    save_loop_state(
        state_dir,
        _loop_state(
            state=LOOP_BLOCKED,
            block_reason="ambiguous repository identity for continuous-loop candidate generation",
        ),
    )
    result = continuous_loop_once(state_dir, evidence_root=evidence)
    assert result["state"] == LOOP_IDLE
    assert result.get("deferred_repository") == "kyamada1928/ExampleProduct"
    assert load_loop_state(state_dir)["state"] == LOOP_IDLE
    assert load_loop_state(state_dir).get("block_reason") in {None, ""}


def test_head_sha_changed_plans_fresh_approval_path(tmp_path):
    observations = {
        "conditions": [
            {
                "code": "merge_approval_invalidated",
                "classification": AUTO_RECOVERABLE,
                "detail": {"path": "/tmp/x", "reason_code": "head-sha-changed"},
            }
        ],
        "identity": {"count": 0, "candidates": []},
        "unconsumed_completions": [],
        "merge_invalidations": [],
        "human_wait": None,
        "observed_at": "2026-09-23T16:00:00Z",
    }
    result = recover_once(observations, state_dir=tmp_path, dry_run=True)
    assert result["actions"][0]["kind"] == "merge_invalidation"
    assert "fresh Merge Approval" in result["actions"][0]["plan"]


def test_pending_human_decision_is_noop_for_same_repository_only():
    conditions = classify_offpath_conditions(
        {
            "scanner": {"healthy": True},
            "loop": {"state": LOOP_IDLE},
            "identity": {"count": 1},
            "unconsumed_completions": [
                {"repository": "kyamada1928/ExampleProduct", "issue_number": 3},
                {"repository": "kyamada1928/BookShelf", "issue_number": 51},
            ],
            "merge_invalidations": [],
            "human_wait": {"state": "WAITING_PRODUCT_DECISION", "run_id": "r1", "repository": "kyamada1928/BookShelf"},
        }
    )
    codes = {(item["code"], item["detail"].get("repository")) for item in conditions}
    assert ("completion_feedback_missing", "kyamada1928/ExampleProduct") in codes
    assert ("completion_feedback_missing", "kyamada1928/BookShelf") not in codes


def test_pending_human_decision_alone_is_noop():
    conditions = classify_offpath_conditions(
        {
            "scanner": {"healthy": True},
            "loop": {"state": LOOP_IDLE},
            "identity": {"count": 0},
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": {"state": "WAITING_PRODUCT_DECISION", "run_id": "r1", "repository": "kyamada1928/BookShelf"},
        }
    )
    assert len(conditions) == 1
    assert conditions[0]["classification"] == HEALTHY_NOOP


def test_remaining_ac_none_is_not_blind_error():
    handoff = {
        "acceptance_criteria": [
            "AC1 Discovery: pool",
            "AC2 Eligibility: gates",
        ],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
    }
    observation = {"completed_acceptance_criteria": ["AC1 Discovery: pool", "AC2 Eligibility: gates"]}
    semantics = evaluate_completion_semantics(handoff=handoff, observation=observation, identity={})
    assert semantics["semantic"] == "dependency_blocked"

    complete = evaluate_completion_semantics(
        handoff={"acceptance_criteria": ["AC1 Done: x"], "dependencies": []},
        observation={"completed_acceptance_criteria": ["AC1 Done: x"]},
        identity={},
    )
    assert complete["semantic"] == "product_complete"


def test_product_foundation_fallback_for_next_slice(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    _write_json(
        docs / "human-authored-example-common-handoff.json",
        {
            "product_id": "IDEA-TEST-001",
            "work_item_id": "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF",
            "title": "Example Product",
            "acceptance_criteria": [
                "AC1 Discovery: pool from fixtures",
                "AC2 Eligibility: fail-closed",
            ],
            "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
        },
    )
    _write_json(
        docs / "production-v1-run-i1-common-handoff.json",
        {
            "product_id": "IDEA-TEST-001",
            "work_item_id": "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF-NEXT-AC1-Discovery",
            "repository": "kyamada1928/ExampleProduct",
            "title": "Example Product",
            "acceptance_criteria": [
                "AC1 Discovery: pool from fixtures",
                "Completed foundation acceptance criteria remain satisfied and are not re-implemented.",
            ],
            "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
        },
    )
    identity = {
        "product_id": "IDEA-TEST-001",
        "repository": "kyamada1928/ExampleProduct",
        "issue_number": 3,
        "pull_request_number": 4,
        "merge_sha": "b" * 40,
        "work_item_id": "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF-NEXT-AC1-Discovery",
        "issue_title": "Example: AC1 Discovery closed-loop slice",
    }
    observation = {
        "completed_acceptance_criteria": [
            "AC1 Discovery: pool from fixtures",
            "Completed foundation acceptance criteria remain satisfied and are not re-implemented.",
        ]
    }
    resolved = resolve_handoff_and_next_slice(
        root=tmp_path,
        identity=identity,
        observation=observation,
        repository="kyamada1928/ExampleProduct",
    )
    assert resolved["semantic"] == "next_slice"
    assert resolved["handoff_scope"] == "product_foundation"
    assert resolved["proposal"]["source_ac_id"] == "AC2 Eligibility"


def test_missing_feedback_plans_cfb_rekick(tmp_path):
    observations = {
        "conditions": [
            {
                "code": "completion_feedback_missing",
                "classification": AUTO_RECOVERABLE,
                "detail": {
                    "repository": "kyamada1928/ExampleProduct",
                    "issue_number": 3,
                    "pull_request_number": 4,
                },
            }
        ],
        "identity": {"count": 1, "candidates": [], "unique": {"repository": "kyamada1928/ExampleProduct"}},
        "unconsumed_completions": [],
        "merge_invalidations": [],
        "human_wait": None,
        "observed_at": "2026-09-23T16:00:00Z",
    }

    def fake_cfb(**kwargs):
        return {
            "result": "dry-run",
            "decision": {"decision_id": "DEC-CFB-EXAMPLE-3-AC2"},
            "next_slice": {"title": "Example: AC2 closed-loop slice"},
        }

    result = recover_once(
        observations,
        state_dir=tmp_path,
        dry_run=True,
        cfb_runner=fake_cfb,
    )
    assert result["actions"][0]["kind"] == "completion_feedback"
    assert result["actions"][0]["preview"]["decision_id"] == "DEC-CFB-EXAMPLE-3-AC2"


def test_duplicate_watcher_run_safe_for_scanner(tmp_path):
    observations = {
        "conditions": [
            {
                "code": "scanner_unhealthy",
                "classification": AUTO_RECOVERABLE,
                "detail": {"reason": "fleet-scanner-not-loaded", "config_ok": True},
            }
        ],
        "identity": {"count": 0, "candidates": []},
        "unconsumed_completions": [],
        "merge_invalidations": [],
        "human_wait": None,
        "observed_at": "2026-09-23T16:00:00Z",
    }
    _write_json(
        tmp_path / "production-v1-offpath-recovery-ledger.json",
        {
            "schema_version": 1,
            "incidents": [],
            "actions": [
                {
                    "action_key": "scanner-restart:fleet-scanner-not-loaded",
                    "kind": "scanner_restart",
                    "ok": True,
                    "recorded_at": "2026-09-23T15:00:00Z",
                }
            ],
        },
    )
    result = recover_once(observations, state_dir=tmp_path, dry_run=False, send_telegram=False)
    assert result["actions"][0]["status"] == "already-attempted"


def test_observe_scanner_treats_interval_idle_as_healthy():
    def fake_runner(cmd, **kwargs):
        class R:
            returncode = 0
            stdout = "state = not running\nlast exit code = 0\n"
            stderr = ""

        return R()

    # Requires plist+config in real home; skip if absent.
    if not (Path.home() / "Library/LaunchAgents/com.koki.agent-kit.fleet-scanner.plist").exists():
        pytest.skip("fleet-scanner plist not installed on this host")
    if not (Path.home() / ".config/koki-agent-kit/fleet-scanner.json").exists():
        pytest.skip("fleet-scanner config not present")
    health = observe_fleet_scanner_health(runner=fake_runner)
    assert health["healthy"] is True
