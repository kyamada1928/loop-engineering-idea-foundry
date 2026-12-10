import json
from pathlib import Path

import pytest

from scripts.completion_feedback_bridge import (
    CompletionFeedbackError,
    build_completion_outcome,
    build_decision_context,
    completion_feedback_eligible,
    completion_identity,
    consumption_status,
    generate_next_slice,
    load_consumption_ledger,
    parse_issue_acceptance_criteria,
    parse_issue_traceability,
    record_consumption,
    run_completion_feedback_bridge,
)


ROOT = Path(__file__).resolve().parents[1]


def _observation(**overrides):
    base = {
        "repository": "kyamada1928/ExampleProduct",
        "issue": {
            "number": 9,
            "title": "ExampleProduct: initial implementation foundation",
            "state": "OPEN",
            "labels": ["agent:done"],
            "body": (
                "## Acceptance Criteria\n"
                "- Project and domain skeleton exists.\n"
                "- Core artifact and data contracts are defined.\n\n"
                "## Traceability\n"
                "- product_id: IDEA-TEST-001\n"
                "- work_item_id: HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF\n"
                "- source_run: human-proposal-IDEA-TEST-001\n"
            ),
        },
        "agent_labels": ["agent:done"],
        "write_claim": {
            "state": "merged",
            "runId": "write-run-1",
            "pullRequestNumber": 10,
            "verificationResult": "PASS",
            "qualityGateResult": "PASS",
        },
        "pull_request": {
            "number": 10,
            "state": "MERGED",
            "merge_sha": "a" * 40,
            "merged_at": "2026-09-23T14:02:14Z",
        },
        "traceability": {
            "product_id": "IDEA-TEST-001",
            "work_item_id": "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF",
            "source_run": "human-proposal-IDEA-TEST-001",
        },
        "completed_acceptance_criteria": [
            "Project and domain skeleton exists.",
            "Core artifact and data contracts are defined.",
        ],
        "observed_at": "2026-09-23T14:02:14Z",
    }
    base.update(overrides)
    return base


def test_parse_issue_traceability_and_acceptance_criteria():
    body = (
        "## Acceptance Criteria\n"
        "- One\n"
        "- Two\n\n"
        "## Traceability\n"
        "- product_id: IDEA-2026-002\n"
        "- work_item_id: HUMAN-PROPOSAL-IDEA-2026-002-COMMON-HANDOFF\n"
    )
    assert parse_issue_acceptance_criteria(body) == ["One", "Two"]
    assert parse_issue_traceability(body)["product_id"] == "IDEA-2026-002"


def test_eligible_when_done_and_merged():
    result = completion_feedback_eligible(_observation())
    assert result == {"eligible": True, "reasons": []}


def test_not_eligible_when_pr_not_merged():
    observation = _observation(pull_request={"number": 10, "state": "OPEN", "merge_sha": "a" * 40})
    result = completion_feedback_eligible(observation)
    assert result["eligible"] is False
    assert "pull-request-not-merged" in result["reasons"]


def test_not_eligible_when_issue_not_done():
    observation = _observation(agent_labels=["agent:pr-open"], issue={
        **_observation()["issue"],
        "labels": ["agent:pr-open"],
    })
    result = completion_feedback_eligible(observation)
    assert result["eligible"] is False
    assert "issue-not-agent-done" in result["reasons"]


def test_completion_identity_binds_issue_pr_product():
    identity = completion_identity(_observation())
    assert identity["repository"] == "kyamada1928/ExampleProduct"
    assert identity["issue_number"] == 9
    assert identity["pull_request_number"] == 10
    assert identity["product_id"] == "IDEA-TEST-001"
    assert len(identity["completion_key"]) == 64


def test_duplicate_consumption_is_idempotent(tmp_path):
    identity = completion_identity(_observation())
    ledger_path = tmp_path / "ledger.json"
    first = record_consumption(
        ledger_path,
        identity,
        feedback_artifact="docs/receipt.json",
        next_slice_proposal_id="NEXT-1",
        decision_id="DEC-1",
    )
    second = record_consumption(
        ledger_path,
        identity,
        feedback_artifact="docs/receipt.json",
        next_slice_proposal_id="NEXT-1",
        decision_id="DEC-1",
    )
    assert first["status"] == "consumed"
    assert second["status"] == "already-consumed"
    assert len(load_consumption_ledger(ledger_path)["consumptions"]) == 1
    assert consumption_status(load_consumption_ledger(ledger_path), identity)["consumed"] is True


def test_wrong_repository_binding_blocked():
    observation = _observation()
    observation["traceability"] = {"product_id": None, "work_item_id": "X"}
    result = completion_feedback_eligible(observation)
    assert result["eligible"] is False
    assert "product-identity-missing" in result["reasons"]


def test_generate_next_slice_preserves_unverified_dependencies():
    handoff = {
        "title": "Example Product",
        "work_item_id": "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF",
        "acceptance_criteria": [
            "AC1 Discovery: generate candidates from fixtures.",
            "AC2 Eligibility: fail-closed gates.",
        ],
        "dependencies": [
            "UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API availability",
            "UNVERIFIED_EXTERNAL_DEPENDENCY [Partner]: rights",
        ],
    }
    observation = _observation()
    identity = completion_identity(observation)
    proposal = generate_next_slice(handoff=handoff, observation=observation, identity=identity)
    assert proposal["source_ac_id"] == "AC1 Discovery"
    assert proposal["external_dependency_impact"]["may_not_promote_to_verified"] is True
    assert proposal["external_dependency_impact"]["remain_unverified"]
    assert "Project and domain skeleton exists." in proposal["completed_slice"]["acceptance_criteria"]


def test_completed_foundation_acs_are_not_selected_as_next_slice_duplicates():
    handoff = {
        "title": "Example Product",
        "acceptance_criteria": [
            "Project and domain skeleton exists.",
            "AC1 Discovery: generate candidates from fixtures.",
        ],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
    }
    observation = _observation()
    identity = completion_identity(observation)
    proposal = generate_next_slice(handoff=handoff, observation=observation, identity=identity)
    assert proposal["source_ac_id"] == "AC1 Discovery"


def test_decision_context_uses_existing_product_improvement_selection():
    observation = _observation()
    identity = completion_identity(observation)
    handoff = {
        "title": "Example Product",
        "acceptance_criteria": ["AC1 Discovery: fixtures"],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
    }
    proposal = generate_next_slice(handoff=handoff, observation=observation, identity=identity)
    context = build_decision_context(
        identity=identity,
        handoff=handoff,
        proposal=proposal,
        source_run="cfb-IDEA-TEST-001-i9",
    )
    assert context["decision_type"] == "existing_product_improvement_selection"
    assert context["target"]["proposal_id"] == proposal["proposal_id"]
    assert " " not in context["decision_id"]
    assert context["decision_id"].startswith("DEC-CFB-")
    assert "Approve" in "\n".join(context["approval_summary"])
    from scripts.m8_telegram_live_trial import build_m8_button_presentation, require_m8_callback_decision_id

    require_m8_callback_decision_id(context["decision_id"])
    presentation = build_m8_button_presentation(context)
    assert len(presentation["blocks"][0]["buttons"][0]["value"].encode("utf-8")) <= 64


def test_build_completion_outcome_marks_agent_done_and_merged():
    observation = _observation()
    identity = completion_identity(observation)
    outcome = build_completion_outcome(observation, identity, source_ref="docs/receipt.json")
    assert outcome["agent_done"]["observed"] is True
    assert outcome["pull_request"]["state"] == "MERGED"
    assert "implementation_terminal_agent_done" in outcome["signals"]


def test_dry_run_bridge_for_generic_fixture(tmp_path, monkeypatch):
    root = tmp_path / "root"
    docs = root / "docs"
    docs.mkdir(parents=True)
    handoff = {
        "product_id": "IDEA-TEST-001",
        "work_item_id": "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF",
        "title": "Example Product",
        "acceptance_criteria": ["AC1 Discovery: fixtures only"],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
    }
    (docs / "example-common-handoff.json").write_text(json.dumps(handoff) + "\n", encoding="utf-8")

    observation = _observation()

    def fake_observe(**_kwargs):
        return observation

    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", fake_observe)
    result = run_completion_feedback_bridge(
        repository="kyamada1928/ExampleProduct",
        issue_number=9,
        root=root,
        state_dir=docs,
        dry_run=True,
        send_telegram=False,
    )
    assert result["result"] == "dry-run"
    assert result["eligibility"]["eligible"] is True
    assert result["next_slice"]["source_ac_id"] == "AC1 Discovery"
    assert result["telegram"]["status"] == "dry_run_not_sent"


def test_not_eligible_when_verification_missing():
    observation = _observation(
        write_claim={
            "state": "merged",
            "runId": "write-run-1",
            "pullRequestNumber": 10,
        }
    )
    result = completion_feedback_eligible(observation)
    assert result["eligible"] is False
    assert "verification-evidence-missing" in result["reasons"]


def test_eligible_when_verification_checkpoint_passed():
    observation = _observation(
        write_claim={
            "state": "merged",
            "runId": "write-run-1",
            "pullRequestNumber": 10,
            "verificationCheckpoint": "passed",
        }
    )
    assert completion_feedback_eligible(observation)["eligible"] is True


def test_duplicate_telegram_send_prevented(tmp_path, monkeypatch):
    root = tmp_path / "root"
    docs = root / "docs"
    docs.mkdir(parents=True)
    handoff = {
        "product_id": "IDEA-TEST-001",
        "work_item_id": "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF",
        "title": "Example Product",
        "acceptance_criteria": ["AC1 Discovery: fixtures only"],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
    }
    (docs / "example-common-handoff.json").write_text(json.dumps(handoff) + "\n", encoding="utf-8")
    (docs / "m9-normalized-outcomes.json").write_text("[]\n", encoding="utf-8")
    (docs / "m9-portfolio-knowledge.json").write_text(
        json.dumps({"schema_version": 1, "outcome_ids": [], "products": {}, "provenance": []}) + "\n",
        encoding="utf-8",
    )
    observation = _observation()
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    sends = []

    def fake_sender(ctx):
        sends.append(ctx["decision_id"])
        return {"messageId": f"msg-{len(sends)}"}

    first = run_completion_feedback_bridge(
        repository="kyamada1928/ExampleProduct",
        issue_number=9,
        root=root,
        state_dir=docs,
        dry_run=False,
        send_telegram=True,
        sender=fake_sender,
    )
    second = run_completion_feedback_bridge(
        repository="kyamada1928/ExampleProduct",
        issue_number=9,
        root=root,
        state_dir=docs,
        dry_run=False,
        send_telegram=True,
        sender=fake_sender,
    )
    assert first["result"] == "telegram-decision-sent"
    assert second["result"] == "already-consumed"
    assert second["telegram"]["status"] == "already_sent"
    assert len(sends) == 1


def test_sanitize_m8_decision_id_removes_spaces_and_fits_budget():
    from scripts.m8_telegram_live_trial import (
        LiveTrialError,
        build_m8_button_presentation,
        require_m8_callback_decision_id,
        sanitize_m8_decision_id,
    )

    safe = sanitize_m8_decision_id("DEC-COMPLETION-IDEA-2026-002-1-AC1 Discovery")
    assert " " not in safe
    assert safe == "DEC-COMPLETION-IDEA-2026-002-1-AC1-Discovery"
    require_m8_callback_decision_id(safe)
    with pytest.raises(LiveTrialError, match="Telegram-callback-safe"):
        build_m8_button_presentation({"decision_id": "DEC-COMPLETION-IDEA-2026-002-1-AC1 Discovery"})


def test_ingress_malformed_callback_ack_is_not_stale_active(tmp_path):
    from scripts.m8_callback_ingress import IngressError, ingest_callback_event

    context_path = tmp_path / "pending.json"
    context_path.write_text(
        json.dumps(
            {
                "decision_id": "DEC-CFB-SAFE",
                "decision_type": "existing_product_improvement_selection",
                "source_run": "cfb-safe",
                "work_item_id": "WI-1",
                "target": {
                    "track": "existing-product",
                    "product_id": "p",
                    "proposal_id": "prop",
                    "repository": "kyamada1928/ExampleProduct",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    log_path = tmp_path / "log.json"
    log_path.write_text("[]\n", encoding="utf-8")
    with pytest.raises(IngressError) as exc:
        ingest_callback_event(
            "m8:v1:approve:DEC-COMPLETION-IDEA-2026-002-1-AC1 Discovery",
            pending_context_path=context_path,
            decision_log_path=log_path,
            state_dir=tmp_path,
        )
    assert exc.value.reason_code == "malformed-callback"
    assert "no longer active" not in exc.value.ack.lower()
