import copy
import json
from pathlib import Path

import pytest

from scripts.github_issue_adapter import draft_github_issue
from scripts.initial_issue_approval import (
    InitialIssueApprovalError,
    execute_initial_issue_decision,
    prepare_initial_issue_approval,
)
from scripts.m8_callback_ingress import ingest_callback_event
from scripts.new_product_fleet_observation import build_initial_issue_foundation_handoff, observe_new_product_fleet
from scripts.telegram_product_decisions import normalize_telegram_response, render_decision_prompt


REPOSITORY = "kyamada1928/example-new-product"
LOCAL_PATH = "/tmp/example-new-product"
OBSERVED_AT = "2026-09-23T00:00:00Z"
ISSUE_URL = "https://github.com/kyamada1928/example-new-product/issues/11"


def _fleet_repository(state="ACTIVE"):
    owner, repo = REPOSITORY.split("/", 1)
    return {
        "repoKey": repo,
        "owner": owner,
        "repo": repo,
        "identity": REPOSITORY,
        "local": {"path": LOCAL_PATH, "realPath": LOCAL_PATH},
        "defaultBranch": "main",
        "state": state,
        "discoveredAt": OBSERVED_AT,
        "activatedAt": OBSERVED_AT if state == "ACTIVE" else None,
        "lastHealthCheckAt": None,
        "reasonCode": None,
    }


def _write_registry(path, repositories):
    path.write_text(json.dumps({"schemaVersion": 1, "repositories": repositories}, indent=2) + "\n", encoding="utf-8")
    return path


def _handoff(**overrides):
    payload = {
        "request_type": "new-project",
        "source_system": "idea-foundry",
        "work_item_id": "EXAMPLE-COMMON-HANDOFF",
        "source_run": "example-new-product",
        "title": "Example New Product",
        "objective": "Build the example product.",
        "acceptance_criteria": ["The full product loop can run after later human-scoped issues."],
        "out_of_scope": ["unrelated platform expansion"],
        "risks": ["scope can expand beyond the first foundation slice"],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [example]: external API availability"],
        "traceability": {
            "source_system": "idea-foundry",
            "source_run": "example-new-product",
            "work_item_id": "EXAMPLE-COMMON-HANDOFF",
            "request_type": "new-project",
            "source_candidate_id": "IDEA-EXAMPLE-001",
            "product_id": "IDEA-EXAMPLE-001",
            "source_artifacts": ["docs/example-product-definition.json"],
        },
        "product_id": "IDEA-EXAMPLE-001",
        "selected_idea_id": "IDEA-EXAMPLE-001",
        "repository_intent": REPOSITORY,
        "implementation_phase": "controlled bootstrap MVP",
    }
    payload.update(overrides)
    return payload


def _trial():
    identity = {
        "full_name": REPOSITORY,
        "html_url": "https://github.com/kyamada1928/example-new-product",
        "name": "example-new-product",
        "owner": "kyamada1928",
    }
    return {
        "schema_version": 1,
        "trial_id": "EXAMPLE-NEW-PRODUCT-TRIAL",
        "current_state": "FLEET_DISCOVERY_PENDING",
        "source_candidate_identity": "IDEA-EXAMPLE-001",
        "common_handoff_work_item": "EXAMPLE-COMMON-HANDOFF",
        "intended_local_path": LOCAL_PATH,
        "github_repository_identity": dict(identity),
        "approved_repository_identity": dict(identity),
        "planned_repository_identity": dict(identity),
        "local_repository_scaffold": "created",
        "external_mutation_flags": {
            "fleet_active_inferred": False,
            "github_repository_created": True,
            "initial_issue_created": False,
            "local_directory_created": True,
            "scaffold_written": True,
        },
        "safety": {
            "fleet_state_altered": False,
            "github_repository_created": False,
            "initial_issue_created": False,
            "local_directory_created": False,
            "scaffold_written": False,
        },
        "initial_issue_eligibility": {
            "eligible": False,
            "blocked_reason": "Fleet ACTIVE authorization is required before creating the initial implementation Issue.",
        },
        "initial_implementation_issue_eligible": False,
        "initial_issue_identity": None,
        "observed_fleet_status": None,
        "fleet_status": "not_observed / not_active",
        "fleet_discovery": "pending_supported_koki_agent_kit_discovery",
        "m7_3b_attempt": {
            "bootstrap_commit_sha": "abc123",
            "initial_issue_created": False,
            "result": "FLEET_DISCOVERY_PENDING",
        },
    }


def _ready(tmp_path, *, state="ACTIVE", handoff=None):
    registry = _write_registry(tmp_path / "fleet-registry.json", [_fleet_repository(state)])
    handoff = _handoff() if handoff is None else handoff
    observed = observe_new_product_fleet(_trial(), handoff, registry_path=registry, observed_at=OBSERVED_AT)
    return observed["trial"], observed["issue_draft"], handoff, registry


def _prepare(trial, draft, handoff, registry, **kwargs):
    return prepare_initial_issue_approval(trial, draft, handoff, registry_path=registry, observed_at=OBSERVED_AT, **kwargs)


def _decision(preview, *, action="approve"):
    word = "APPROVED" if action == "approve" else "REJECTED"
    return normalize_telegram_response(
        preview["context"],
        response_text=f"{word} {preview['context']['work_item_id']}",
        human_actor={"kind": "telegram_user", "id": "operator"},
        observed_at=OBSERVED_AT,
        provenance={
            "transport": "telegram",
            "callback_contract": "m8:v1",
            "callback_action": action,
            "raw_response_classification": "button_callback",
            "implementation_authority_granted": False,
        },
    )


def _issue():
    return {"number": 11, "url": ISSUE_URL}


def test_initial_issue_ready_generates_telegram_request(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    sent = []
    preview = _prepare(trial, draft, handoff, registry, sender=lambda prompt, presentation: sent.append((prompt, presentation)))

    assert preview["eligible"] is True
    assert preview["decision_type_label"] == "Initial Issue Approval"
    assert preview["decision_type"] == "initial_issue_approval"
    assert preview["candidate"] == "IDEA-EXAMPLE-001"
    assert preview["repository"] == REPOSITORY
    assert preview["issue_title"] == "Example New Product: initial implementation foundation"
    assert preview["actions"] == ["approve", "reject"]
    assert preview["button_labels"] == ["✅ 承認", "❌ 却下"]
    assert "project/domain skeleton" in preview["prompt"]
    assert "NOT included" in preview["prompt"]
    assert "1 UNVERIFIED" in preview["prompt"]
    assert "このIssueを実装しますか？" in preview["prompt"]
    assert "Build the example product." not in preview["prompt"]
    assert draft["body"] not in preview["prompt"]
    assert "The full product loop can run after later human-scoped issues." not in preview["prompt"]
    assert sent[0][1]["blocks"][0]["buttons"][0]["value"].startswith("m8:v1:approve:")
    assert len(sent[0][1]["blocks"][0]["buttons"][0]["value"].encode("utf-8")) <= 64


def test_wrong_lifecycle_state_generates_no_request(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    trial["current_state"] = "FLEET_DISCOVERY_PENDING"
    preview = _prepare(trial, draft, handoff, registry, sender=lambda *_args: pytest.fail("sender called"))

    assert preview["eligible"] is False
    assert preview["reason"] == "trial state must be INITIAL_ISSUE_READY"
    assert preview["actions"] == []


def test_missing_draft_is_blocked(tmp_path):
    trial, _draft, handoff, registry = _ready(tmp_path)
    preview = _prepare(trial, None, handoff, registry, sender=lambda *_args: pytest.fail("sender called"))

    assert preview["eligible"] is False
    assert preview["reason"] == "canonical issue draft is missing"


def test_fleet_not_active_is_blocked(tmp_path):
    registry = _write_registry(tmp_path / "fleet-registry.json", [_fleet_repository("ACTIVE")])
    handoff = _handoff()
    observed = observe_new_product_fleet(_trial(), handoff, registry_path=registry, observed_at=OBSERVED_AT)
    inactive = _write_registry(tmp_path / "inactive.json", [_fleet_repository("ONBOARDING")])
    preview = _prepare(
        observed["trial"],
        observed["issue_draft"],
        handoff,
        inactive,
        sender=lambda *_args: pytest.fail("sender called"),
    )

    assert preview["eligible"] is False
    assert preview["reason"] == "Fleet state is not ACTIVE"


def test_duplicate_request_does_not_send_twice(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    pending = []
    sent = []
    sender = lambda prompt, presentation: sent.append(prompt)
    first = _prepare(trial, draft, handoff, registry, pending_requests=pending, sender=sender)
    second = _prepare(trial, draft, handoff, registry, pending_requests=pending, sender=sender)

    assert first["send_status"] == "sent"
    assert second["send_status"] == "replayed"
    assert second["decision_id"] == first["decision_id"]
    assert len(sent) == 1
    assert len(pending) == 1


def test_approve_records_one_issue_identity_and_agent_ready(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    preview = _prepare(trial, draft, handoff, registry)
    decision = _decision(preview)
    created = []
    labeled = []

    result = execute_initial_issue_decision(
        trial,
        draft,
        handoff,
        decision,
        registry_path=registry,
        create_issue=lambda payload: created.append(payload) or _issue(),
        add_issue_label=lambda repository, number, label: labeled.append((repository, number, label)),
        explicit_live=True,
    )

    assert decision["result"] == "approved"
    assert decision["authorities"]["initial_issue_approved"] is True
    assert decision["authorities"]["agent_ready_allowed"] is False
    assert decision["authorities"]["implementation_write_approved"] is False
    assert result["trial"]["initial_issue_decision"]["authority"] == "telegram"
    assert result["trial"]["initial_issue_decision"]["draft_fingerprint"] == preview["draft_fingerprint"]
    assert len(created) == 1
    assert created[0]["repository"] == REPOSITORY
    assert created[0]["title"] == "Example New Product: initial implementation foundation"
    assert result["issue"]["number"] == 11
    assert result["issue"]["url"] == ISSUE_URL
    assert result["trial"]["initial_issue_identity"]["repository"] == REPOSITORY
    assert result["trial"]["external_mutation_flags"]["initial_issue_created"] is True
    assert labeled == [(REPOSITORY, 11, "agent:ready")]
    assert result["trial"]["current_state"] == "AGENT_READY"
    assert result["agent_ready"] is True


def test_repeated_approve_does_not_create_duplicate_issue(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    decision = _decision(_prepare(trial, draft, handoff, registry))
    created = []
    labeled = []

    def create_issue(payload):
        created.append(payload)
        return _issue()

    def add_label(repository, number, label):
        labeled.append((repository, number, label))

    first = execute_initial_issue_decision(
        trial, draft, handoff, decision, registry_path=registry, create_issue=create_issue, add_issue_label=add_label, explicit_live=True
    )
    second = execute_initial_issue_decision(
        first["trial"], draft, handoff, decision, registry_path=registry, create_issue=create_issue, add_issue_label=add_label, explicit_live=True
    )

    assert second["status"] == "replayed"
    assert len(created) == 1
    assert len(labeled) == 1
    assert second["issue"]["number"] == 11


def test_reject_creates_no_issue_and_no_agent_ready(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    decision = _decision(_prepare(trial, draft, handoff, registry), action="reject")

    result = execute_initial_issue_decision(
        trial,
        draft,
        handoff,
        decision,
        registry_path=registry,
        create_issue=lambda _payload: pytest.fail("issue created"),
        add_issue_label=lambda *_args: pytest.fail("agent:ready added"),
        explicit_live=True,
    )
    replay = execute_initial_issue_decision(
        result["trial"],
        draft,
        handoff,
        decision,
        registry_path=registry,
        create_issue=lambda _payload: pytest.fail("issue created"),
        add_issue_label=lambda *_args: pytest.fail("agent:ready added"),
        explicit_live=True,
    )

    assert result["status"] == "rejected"
    assert result["issue"] is None
    assert result["agent_ready"] is False
    assert result["trial"]["current_state"] == "INITIAL_ISSUE_READY"
    assert result["trial"]["initial_issue_identity"] is None
    assert result["trial"]["external_mutation_flags"]["initial_issue_created"] is False
    assert "Revise the initial issue draft" in result["trial"]["initial_issue_rejection"]["next_action"]
    assert replay["status"] == "replayed"
    assert replay["trial"]["initial_issue_identity"] is None


def test_stale_draft_approval_is_rejected(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    decision = _decision(_prepare(trial, draft, handoff, registry))
    revised = _handoff(title="Example New Product Revised")
    revised_draft = draft_github_issue(build_initial_issue_foundation_handoff(revised))

    with pytest.raises(InitialIssueApprovalError, match="stale draft approval"):
        execute_initial_issue_decision(
            trial,
            revised_draft,
            revised,
            decision,
            registry_path=registry,
            create_issue=lambda _payload: pytest.fail("issue created"),
            add_issue_label=lambda *_args: pytest.fail("agent:ready added"),
            explicit_live=True,
        )


def test_draft_fingerprint_mismatch_is_rejected(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    decision = _decision(_prepare(trial, draft, handoff, registry))
    tampered = copy.deepcopy(draft)
    tampered["body"] = tampered["body"] + "\nTampered.\n"

    with pytest.raises(InitialIssueApprovalError, match="draft fingerprint mismatch"):
        execute_initial_issue_decision(
            trial,
            tampered,
            handoff,
            decision,
            registry_path=registry,
            create_issue=lambda _payload: pytest.fail("issue created"),
            add_issue_label=lambda *_args: pytest.fail("agent:ready added"),
            explicit_live=True,
        )


def test_partial_issue_creation_failure_does_not_add_agent_ready(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    decision = _decision(_prepare(trial, draft, handoff, registry))

    with pytest.raises(InitialIssueApprovalError, match="GitHub Issue creation failed after approval persisted") as exc:
        execute_initial_issue_decision(
            trial,
            draft,
            handoff,
            decision,
            registry_path=registry,
            create_issue=lambda _payload: (_ for _ in ()).throw(RuntimeError("github down")),
            add_issue_label=lambda *_args: pytest.fail("agent:ready added"),
            explicit_live=True,
        )

    partial = exc.value.trial
    assert partial["initial_issue_decision"]["result"] == "approved"
    assert partial["initial_issue_identity"] is None
    assert partial["current_state"] == "INITIAL_ISSUE_READY"
    assert partial["external_mutation_flags"]["initial_issue_created"] is False


def test_reconciliation_after_partial_success_adds_agent_ready_once(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    decision = _decision(_prepare(trial, draft, handoff, registry))
    created = []
    labeled = []

    def create_issue(payload):
        created.append(payload)
        return _issue()

    def fail_label(*_args):
        labeled.append("failed")
        raise RuntimeError("label failed")

    with pytest.raises(InitialIssueApprovalError, match="agent:ready label failed after Issue creation") as exc:
        execute_initial_issue_decision(
            trial, draft, handoff, decision, registry_path=registry, create_issue=create_issue, add_issue_label=fail_label, explicit_live=True
        )

    partial = exc.value.trial
    assert partial["current_state"] == "INITIAL_ISSUE_CREATED_PENDING_HUMAN_CONFIRMATION"
    assert partial["initial_issue_identity"]["number"] == 11
    assert partial["initial_issue_identity"]["agent_ready"] is False

    reconciled = execute_initial_issue_decision(
        partial,
        draft,
        handoff,
        decision,
        registry_path=registry,
        create_issue=create_issue,
        add_issue_label=lambda repository, number, label: labeled.append((repository, number, label)),
        explicit_live=True,
    )

    assert len(created) == 1
    assert reconciled["trial"]["current_state"] == "AGENT_READY"
    assert reconciled["issue"]["agent_ready"] is True
    assert labeled[-1] == (REPOSITORY, 11, "agent:ready")


def test_non_telegram_provenance_is_not_approval(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    preview = _prepare(trial, draft, handoff, registry)
    decision = _decision(preview)
    decision["provenance"]["transport"] = "cursor_chat"

    with pytest.raises(InitialIssueApprovalError, match="Telegram or Discord decision artifact is required"):
        execute_initial_issue_decision(
            trial,
            draft,
            handoff,
            decision,
            registry_path=registry,
            create_issue=lambda _payload: pytest.fail("issue created"),
            add_issue_label=lambda *_args: pytest.fail("agent:ready added"),
            explicit_live=True,
        )


def test_existing_handoff_telegram_decision_is_unchanged():
    context = {
        "decision_id": "DEC-M8-TG-001",
        "decision_type": "handoff_confirmation",
        "target": {"track": "handoff", "work_item_id": "WORK-M8-001", "request_type": "new-project"},
        "source_run": "m8-trial-run",
        "work_item_id": "WORK-M8-001",
    }
    prompt = render_decision_prompt(context)
    decision = normalize_telegram_response(
        context,
        response_text="APPROVED WORK-M8-001",
        human_actor={"kind": "telegram_user", "id": "tg-123"},
        observed_at=OBSERVED_AT,
        provenance={"transport": "telegram", "message_id": "99"},
    )

    assert "does not grant implementation write approval, add agent:ready" in prompt
    assert decision["authorities"]["agent_ready_allowed"] is False
    assert decision["authorities"]["implementation_write_approved"] is False
    assert decision["authorities"]["initial_issue_approved"] is False
    assert decision["result"] == "approved"


def test_callback_ingress_records_initial_issue_decision_without_mutation(tmp_path):
    trial, draft, handoff, registry = _ready(tmp_path)
    preview = _prepare(trial, draft, handoff, registry)
    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    context_path.write_text(json.dumps(preview["context"]) + "\n", encoding="utf-8")
    log_path.write_text("[]\n", encoding="utf-8")

    result = ingest_callback_event(
        f"m8:v1:approve:{preview['decision_id']}",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "900"},
        human_actor={"kind": "telegram_user", "id": "operator"},
        observed_at=OBSERVED_AT,
    )

    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "approved"
    assert result["decision"]["authorities"]["initial_issue_approved"] is True
    assert result["decision"]["authorities"]["agent_ready_allowed"] is False
    assert trial["initial_issue_identity"] is None
    assert trial["current_state"] == "INITIAL_ISSUE_READY"


def test_runtime_does_not_hardcode_current_product():
    source = Path("scripts/initial_issue_approval.py").read_text(encoding="utf-8")
    assert "example-habit-tracker" not in source
    assert "IDEA-2026-002" not in source
