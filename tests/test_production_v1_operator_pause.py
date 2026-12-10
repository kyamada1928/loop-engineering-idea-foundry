"""Operator pause / maintenance window + Product/Issue Ready DEFER."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.m8_telegram_live_trial import m8_callback_value, parse_m8_callback
from scripts.production_v1_continuous_loop import (
    LOOP_IDLE,
    LOOP_PAUSED,
    LOOP_PAUSE_REQUESTED,
    LOOP_WAITING_PRODUCT_DECISION,
    continuous_loop_once,
    load_loop_state,
    request_operator_pause,
    resume_operator_pause,
    save_loop_state,
)
from scripts.production_v1_issue_ready import ingest_issue_ready_callback, parse_pv1_issue_callback
from scripts.production_v1_runner import advance_run, create_run, load_state, save_state
from scripts.product_decisions import validate_decision


BOOKSHELF = "kyamada1928/BookShelf"
ROOT = Path(__file__).resolve().parents[1]


def _write_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_state(path, run):
    save_state(run, path)
    return path


def _selected_run_003_like():
    run = advance_run(
        create_run(
            run_id="production-v1-20260824-003",
            run_type="existing-project",
            work_item_id="PV1-003-BOOKSHELF-EVO-007",
            repository=BOOKSHELF,
            product_id="bookshelf",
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
        },
        "repository": {"full_name": BOOKSHELF},
        "target": {
            "track": "existing-product",
            "product_id": "bookshelf",
            "proposal_id": "PV1-EVO-007",
            "repository": BOOKSHELF,
        },
    }
    return advance_run(run, decisions={"product": "selected"})


def _complete_run():
    run = _selected_run_003_like()
    run["state"] = "COMPLETE"
    run["external_identities"] = {"github_issue_number": 31, "pull_request_number": 32}
    run["feedback"] = {"m9_feedback_connected": True, "mode": "deferred_or_injected"}
    return run


def _seed_docs(tmp_path):
    docs = tmp_path / "docs"
    _write_state(docs / "production-v1-run-003-state.json", _complete_run())
    _write_json(docs / "m8-telegram-product-decisions-log.json", [])
    return docs


def test_request_pause_without_pending_goes_paused(tmp_path):
    docs = _seed_docs(tmp_path)
    save_loop_state(
        docs,
        {
            "schema_version": 1,
            "state": LOOP_IDLE,
            "pending_decision": None,
            "operator_pause": None,
            "deferred_decisions": [],
            "rejected_decisions": [],
            "completed_run_observations": [],
            "candidate_attempts": 0,
        },
    )
    result = request_operator_pause(
        docs, reason="discord-migration-window", paused_by={"kind": "operator", "id": "test"}
    )
    assert result["state"] == LOOP_PAUSED
    loop = load_loop_state(docs)
    assert loop["state"] == LOOP_PAUSED
    assert loop["operator_pause"]["requested"] is True
    assert loop["operator_pause"]["reason"] == "discord-migration-window"
    assert loop["operator_pause"]["resume_token"]
    assert loop["operator_pause"]["paused_at"]


def test_pause_survives_reload(tmp_path):
    docs = _seed_docs(tmp_path)
    save_loop_state(docs, {"schema_version": 1, "state": LOOP_IDLE, "pending_decision": None})
    request_operator_pause(docs, reason="maintenance", paused_by={"kind": "operator", "id": "op"})
    assert load_loop_state(docs)["state"] == LOOP_PAUSED


def test_pause_prevents_prepare_next_run(tmp_path):
    docs = _seed_docs(tmp_path)
    request_operator_pause(docs, reason="maintenance", paused_by={"kind": "operator", "id": "op"})
    sent = []
    result = continuous_loop_once(
        docs, evidence_root=ROOT, sender=lambda p: sent.append(p) or {"messageId": "x"}
    )
    assert result["state"] == LOOP_PAUSED
    assert sent == []
    assert not list(docs.glob("production-v1-run-004-state.json"))


def test_pause_requested_freezes_pending_product_decision(tmp_path):
    docs = _seed_docs(tmp_path)
    first = continuous_loop_once(
        docs, evidence_root=ROOT, sender=lambda _p: {"messageId": "845"}
    )
    assert first["state"] == LOOP_WAITING_PRODUCT_DECISION
    decision_id = first["pending_decision"]["decision_id"]

    paused = request_operator_pause(docs, reason="migration", paused_by={"kind": "operator", "id": "op"})
    assert paused["state"] == LOOP_PAUSE_REQUESTED
    assert load_loop_state(docs)["pending_decision"]["decision_id"] == decision_id

    sent = []
    again = continuous_loop_once(
        docs, evidence_root=ROOT, sender=lambda p: sent.append(p) or {"messageId": "dup"}
    )
    assert again["state"] == LOOP_PAUSE_REQUESTED
    assert sent == []
    assert load_loop_state(docs)["pending_decision"]["decision_id"] == decision_id


def test_product_decision_defer_with_pause_reaches_paused(tmp_path):
    docs = _seed_docs(tmp_path)
    continuous_loop_once(docs, evidence_root=ROOT, sender=lambda _p: {"messageId": "845"})
    request_operator_pause(docs, reason="migration", paused_by={"kind": "operator", "id": "op"})
    pending = load_loop_state(docs)["pending_decision"]
    decision_id = pending["decision_id"]
    proposal_id = pending["proposal_id"]
    deferred = validate_decision(
        {
            "decision_id": decision_id,
            "decision_type": "existing_product_improvement_selection",
            "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": proposal_id},
            "result": "deferred",
            "human_actor": {"kind": "telegram_user", "id": "8000000001"},
            "source_run": pending["run_id"],
            "work_item_id": pending["work_item_id"],
            "proposal": {"proposal_id": proposal_id},
            "product": {"product_id": "bookshelf"},
            "repository": {"full_name": BOOKSHELF},
            "observed_at": "2026-09-25T14:20:00Z",
            "provenance": {"callback_action": "defer", "callback_contract": "m8:v1"},
        }
    )
    _write_json(docs / "m8-telegram-product-decisions-log.json", [deferred])
    result = continuous_loop_once(docs, evidence_root=ROOT, sender=lambda _p: {"messageId": "no"})
    assert result["state"] == LOOP_PAUSED
    loop = load_loop_state(docs)
    assert loop["pending_decision"] is None
    assert any(item.get("decision_id") == decision_id for item in loop.get("deferred_decisions") or [])
    run = load_state(docs / pending["run_state_path"])
    assert run["state"] == "BLOCKED"
    assert run["human_decisions"].get("product") == "deferred"


def test_reject_semantics_unchanged_without_pause(tmp_path):
    docs = _seed_docs(tmp_path)
    continuous_loop_once(docs, evidence_root=ROOT, sender=lambda _p: {"messageId": "1"})
    pending = load_loop_state(docs)["pending_decision"]
    proposal_id = pending["proposal_id"]
    rejected = validate_decision(
        {
            "decision_id": pending["decision_id"],
            "decision_type": "existing_product_improvement_selection",
            "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": proposal_id},
            "result": "rejected",
            "human_actor": {"kind": "telegram_user", "id": "1"},
            "source_run": pending["run_id"],
            "work_item_id": pending["work_item_id"],
            "proposal": {"proposal_id": proposal_id},
            "product": {"product_id": "bookshelf"},
            "repository": {"full_name": BOOKSHELF},
            "observed_at": "2026-09-25T14:20:00Z",
            "provenance": {},
        }
    )
    _write_json(docs / "m8-telegram-product-decisions-log.json", [rejected])
    result = continuous_loop_once(docs, evidence_root=ROOT, sender=None)
    assert result["state"] == LOOP_IDLE
    run = load_state(docs / pending["run_state_path"])
    assert run["human_decisions"]["product"] == "rejected"


def test_resume_restores_idle_and_allows_next_candidate(tmp_path):
    docs = _seed_docs(tmp_path)
    request_operator_pause(docs, reason="maintenance", paused_by={"kind": "operator", "id": "op"})
    token = load_loop_state(docs)["operator_pause"]["resume_token"]
    resume_operator_pause(docs, resume_token=token)
    assert load_loop_state(docs)["state"] == LOOP_IDLE
    result = continuous_loop_once(
        docs, evidence_root=ROOT, sender=lambda _p: {"messageId": "after-resume"}
    )
    assert result["state"] == LOOP_WAITING_PRODUCT_DECISION
    assert result["pending_decision"]["telegram"]["messageId"] == "after-resume"


def test_resume_rejects_wrong_token(tmp_path):
    docs = _seed_docs(tmp_path)
    request_operator_pause(docs, reason="maintenance", paused_by={"kind": "operator", "id": "op"})
    with pytest.raises(ValueError, match="resume_token"):
        resume_operator_pause(docs, resume_token="wrong-token")


def test_m8_callback_defer_roundtrip():
    parsed = parse_m8_callback(m8_callback_value("defer", "DEC-PV1-007-PRODUCT-001"))
    assert parsed == {"action": "defer", "decision_id": "DEC-PV1-007-PRODUCT-001"}


def test_issue_ready_defer_callback_parses():
    parsed = parse_pv1_issue_callback("pv1:issue:defer:production-v1-20260824-006")
    assert parsed["action"] == "defer"
    assert parsed["run_id"] == "production-v1-20260824-006"


def test_issue_ready_defer_creates_no_issue_authority(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    run_id = "production-v1-20260824-006"
    context = {
        "schema_version": 1,
        "run_id": run_id,
        "source_run": run_id,
        "work_item_id": "PV1-006-BOOKSHELF-EVO-010",
        "proposal_id": "PV1-EVO-010",
        "repository": BOOKSHELF,
        "product_decision_id": "DEC-PV1-006-PRODUCT-001",
        "telegram": {"messageId": "813", "sender_id": "8000000001"},
        "accepted_message_ids": ["813"],
        "callback_contract": {
            "ready": f"pv1:issue:ready:{run_id}",
            "reject": f"pv1:issue:reject:{run_id}",
            "duplicate": f"pv1:issue:duplicate:{run_id}",
            "defer": f"pv1:issue:defer:{run_id}",
        },
    }
    pending_path = docs / "production-v1-current-pending-issue-ready-context.json"
    _write_json(pending_path, context)
    log_path = docs / "production-v1-issue-ready-decisions-log.json"
    _write_json(log_path, [])
    result = ingest_issue_ready_callback(
        f"pv1:issue:defer:{run_id}",
        pending_context_path=pending_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "813"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at="2026-09-25T14:20:00Z",
    )
    assert result["decision"]["result"] == "deferred"
    assert result["decision"]["authorities"]["github_issue_create_authorized"] is False
    assert result["decision"]["authorities"]["agent_ready_authorized"] is False


def test_validate_existing_improvement_accepts_deferred():
    decision = validate_decision(
        {
            "decision_id": "DEC-PV1-007-PRODUCT-001",
            "decision_type": "existing_product_improvement_selection",
            "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": "PV1-EVO-011"},
            "result": "deferred",
            "human_actor": {"kind": "telegram_user", "id": "1"},
            "source_run": "production-v1-20260824-007",
            "work_item_id": "PV1-007-BOOKSHELF-EVO-011",
            "proposal": {"proposal_id": "PV1-EVO-011"},
            "product": {"product_id": "bookshelf"},
            "repository": {"full_name": BOOKSHELF},
            "observed_at": "2026-09-25T14:20:00Z",
            "provenance": {},
        }
    )
    assert decision["result"] == "deferred"
    assert decision["effective"] is False


def test_dry_run_007_pause_then_defer_path(tmp_path):
    docs = _seed_docs(tmp_path)
    continuous_loop_once(docs, evidence_root=ROOT, sender=lambda _p: {"messageId": "845"})
    request_operator_pause(
        docs, reason="discord-migration-window", paused_by={"kind": "operator", "id": "dry-run"}
    )
    assert load_loop_state(docs)["state"] == LOOP_PAUSE_REQUESTED
    pending = load_loop_state(docs)["pending_decision"]
    proposal_id = pending["proposal_id"]
    deferred = validate_decision(
        {
            "decision_id": pending["decision_id"],
            "decision_type": "existing_product_improvement_selection",
            "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": proposal_id},
            "result": "deferred",
            "human_actor": {"kind": "telegram_user", "id": "8000000001"},
            "source_run": pending["run_id"],
            "work_item_id": pending["work_item_id"],
            "proposal": {"proposal_id": proposal_id},
            "product": {"product_id": "bookshelf"},
            "repository": {"full_name": BOOKSHELF},
            "observed_at": "2026-09-25T14:20:00Z",
            "provenance": {"callback_action": "defer"},
        }
    )
    _write_json(docs / "m8-telegram-product-decisions-log.json", [deferred])
    before = set(docs.glob("production-v1-run-*-state.json"))
    result = continuous_loop_once(docs, evidence_root=ROOT, sender=lambda _p: {"messageId": "nope"})
    after = set(docs.glob("production-v1-run-*-state.json"))
    assert result["state"] == LOOP_PAUSED
    assert before == after
    assert load_loop_state(docs)["pending_decision"] is None
