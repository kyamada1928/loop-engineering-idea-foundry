import copy
import json
from pathlib import Path

import pytest

from scripts.m8_callback_ingress import IngressError, ingest_callback_event
from scripts.production_v1_continuous_loop import append_pre_implementation_review
from scripts.production_v1_issue_ready import (
    IssueReadyError,
    IssueReadyExecutionError,
    build_issue_ready_pending_context,
    build_issue_ready_presentation,
    execute_authorized_issue_ready,
    ingest_issue_ready_callback,
    issue_ready_prompt_text,
    maybe_send_issue_ready_prompt,
    parse_pv1_issue_callback,
)
from scripts.production_v1_runner import advance_run, create_run, reconcile_waiting_agent_ready_gate, save_state
from scripts.production_v1_supervisor import supervise_once, supervisor_status
from scripts.runtime_state import resolve_artifact_ref


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _existing_run(run_id="production-v1-20260824-009", work_item_id="PV1-009-BOOKSHELF-EVO-013", proposal_id="PV1-EVO-013"):
    return create_run(
        run_id=run_id,
        run_type="existing-project",
        work_item_id=work_item_id,
        repository="kyamada1928/BookShelf",
        product_id="bookshelf",
        proposal_id=proposal_id,
    )


def _pending_context(run):
    return {
        "decision_id": "DEC-PV1-009-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {
            "proposal_id": run["proposal_id"],
            "source_proposal_id": "EVO-008",
            "title": "Improve BookShelf: Direct messages are listed as unimplemented",
            "problem_opportunity": "Direct messages are listed as unimplemented",
            "proposed_change": "Define the smallest messaging contract implied by the documented DM gap before building delivery infrastructure.",
            "objective": "Define the smallest messaging contract implied by the documented DM gap before building delivery infrastructure.",
            "risks": ["Messaging policy, privacy, and moderation requirements are unspecified"],
            "dependencies": ["README.md#未実装"],
            "scope_estimate": "large",
        },
        "repository": {"full_name": "kyamada1928/BookShelf"},
        "target": {
            "track": "existing-product",
            "product_id": "bookshelf",
            "proposal_id": run["proposal_id"],
            "repository": "kyamada1928/BookShelf",
        },
    }


def _waiting_issue_ready_run(tmp_path):
    run = advance_run(_existing_run())
    run["pending_decision_context"] = _pending_context(run)
    return supervise_once(run, {"product_decisions": [{"decision_id": "DEC-PV1-009-PRODUCT-001", "result": "selected", "source_run": run["run_id"]}], "fleet_status": "ACTIVE"}, root=tmp_path)["run"]


def _issue_pending(run):
    return build_issue_ready_pending_context(run)


def _ingest_ready(tmp_path, run, action="ready", run_id=None, sender="8000000001", message_id="601"):
    context_path = tmp_path / "pending-issue-ready.json"
    log_path = tmp_path / "issue-ready-log.json"
    _write_json(context_path, _issue_pending(run))
    _write_json(log_path, [])
    callback = f"pv1:issue:{action}:{run_id or run['run_id']}"
    return ingest_issue_ready_callback(
        callback,
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": message_id},
        human_actor={"kind": "telegram_user", "id": sender},
    )


def _created_issue(number=88):
    return {"number": number, "url": f"https://github.com/kyamada1928/BookShelf/issues/{number}"}


def test_issue_ready_gate_uses_telegram_inline_buttons():
    run = advance_run(_existing_run(), decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})
    gate = run["pending_gate"]
    assert gate["gate"] == "agent_ready_confirmation"
    assert gate["interface"] == "Telegram inline button"
    assert gate["required_action"] == "Review Issue draft and explicitly authorize Issue creation + agent:ready"


def test_stale_github_manual_issue_gate_is_migrated_to_telegram():
    run = advance_run(_existing_run(), decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})
    run["pending_gate"]["interface"] = "GitHub manual action"
    run["pending_gate"]["required_action"] = "Confirm Issue and add first agent:ready manually"
    run["human_touchpoints"][-1]["interface"] = "GitHub manual action"
    run = advance_run(run)
    assert run["pending_gate"]["interface"] == "Telegram inline button"
    assert run["pending_gate"]["required_action"] == "Review Issue draft and explicitly authorize Issue creation + agent:ready"


def test_issue_review_message_is_short_and_has_no_terminal_commands(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    text = issue_ready_prompt_text(run)
    presentation = build_issue_ready_presentation(run)
    buttons = [button for block in presentation["blocks"] if block.get("type") == "buttons" for button in block.get("buttons") or []]
    values = [button["value"] for button in buttons]
    labels = [button["label"] for button in buttons]
    assert text.startswith("Production V1 — Issue Review")
    assert "Product: BookShelf" in text
    assert "Run: #009" in text
    assert "Direct messages are listed as unimplemented" in text
    assert "gh " not in text
    assert "terminal" not in text.lower()
    assert labels == ["Create Issue + Ready", "Reject", "Duplicate", "Defer"]
    assert values == [
        f"pv1:issue:ready:{run['run_id']}",
        f"pv1:issue:reject:{run['run_id']}",
        f"pv1:issue:duplicate:{run['run_id']}",
        f"pv1:issue:defer:{run['run_id']}",
    ]


def test_issue_ready_slice_presentation_uses_program_and_canonical_slice_name(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    context, proposal = run["pending_decision_context"], run["pending_decision_context"]["proposal"]
    context["product"] = {"product_id": "DLSM-V1", "name": "Development Loop Self-Maintenance V1"}
    proposal["slice"] = {
        "slice_id": "M1",
        "name": "Bounded Identity & S6 Recovery",
        "goal_id": "DLSM-V1",
    }
    text = issue_ready_prompt_text(run)
    assert "Program: Development Loop Self-Maintenance V1" in text
    assert "Slice: M1 — Bounded Identity & S6 Recovery" in text
    assert "Program: unspecified" not in text
    assert "Slice: {'slice_id'" not in text


def test_product_approve_does_not_create_github_issue_or_agent_ready(tmp_path):
    created = []
    labeled = []
    run = advance_run(_existing_run())
    run["pending_decision_context"] = _pending_context(run)
    result = supervise_once(
        run,
        {"product_decisions": [{"decision_id": "DEC-PV1-009-PRODUCT-001", "result": "selected", "source_run": run["run_id"]}], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(),
        add_issue_label=lambda *args, **kwargs: labeled.append(args),
    )
    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["run"]["external_identities"].get("github_issue_number") is None
    assert result["run"]["human_decisions"].get("agent_ready") is None
    assert result["run"]["authority"]["agent_ready_auto_added"] is False
    assert result["run"]["authority"]["implementation_write_approved"] is False
    assert created == []
    assert labeled == []
    draft = json.loads(resolve_artifact_ref(result["run"]["artifact_refs"]["issue_draft"], root=tmp_path).read_text(encoding="utf-8"))
    assert draft["mutation_performed"] is False
    assert "agent:ready" not in draft["labels"]


def test_issue_ready_approve_creates_exact_issue_and_adds_agent_ready(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    created = []
    labeled = []
    ingested = _ingest_ready(tmp_path, run)
    assert ingested["decision"]["result"] == "ready"
    assert ingested["decision"]["authorities"]["write_approval_granted"] is False
    assert ingested["decision"]["authorities"]["merge_approval_granted"] is False

    result = supervise_once(
        run,
        {"issue_ready_decisions": [ingested["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(91),
        add_issue_label=lambda repository, number, label="agent:ready": labeled.append((repository, number, label)),
    )

    assert len(created) == 1
    assert created[0]["title"] == "Improve BookShelf: Direct messages are listed as unimplemented"
    assert created[0]["body"].startswith("## Title")
    assert "agent:ready" not in created[0]["labels"]
    assert labeled == [("kyamada1928/BookShelf", 91, "agent:ready")]
    assert result["run"]["external_identities"]["github_issue_number"] == 91
    assert result["run"]["human_decisions"]["agent_ready"] == "approved"
    assert result["run"]["state"] == "AGENT_READY"
    assert result["run"]["pending_gate"]["gate"] == "agent_kit_pickup"
    assert result["run"]["authority"]["agent_ready_auto_added"] is False
    assert result["run"]["authority"]["implementation_write_approved"] is False
    assert result["run"]["last_observed_external_state"].get("write_approval") is None
    assert result["run"]["human_decisions"].get("final_merge") is None


def test_issue_ready_reject_does_not_start_implementation(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    ingested = _ingest_ready(tmp_path, run, action="reject")
    created = []
    result = supervise_once(
        run,
        {"issue_ready_decisions": [ingested["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(),
        add_issue_label=lambda *args, **kwargs: None,
    )
    assert created == []
    assert result["run"]["state"] == "BLOCKED"
    assert "agent:ready confirmation rejected" in result["run"]["block_reason"]
    assert result["run"]["external_identities"].get("github_issue_number") is None


def test_issue_ready_duplicate_uses_existing_blocked_semantics(tmp_path):
    docs = tmp_path / "docs"
    run = _waiting_issue_ready_run(tmp_path)
    save_state(run, docs / "production-v1-run-009-state.json")
    ingested = _ingest_ready(tmp_path, run, action="duplicate")
    review = append_pre_implementation_review(
        docs,
        {
            "decision_id": run["pending_decision_context"]["decision_id"],
            "run_id": run["run_id"],
            "source_run": run["run_id"],
            "work_item_id": run["work_item_id"],
            "result": "duplicate",
            "product_result": "selected",
        },
    )
    result = supervise_once(
        run,
        {"issue_ready_decisions": [ingested["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: (_ for _ in ()).throw(AssertionError("Issue must not be created")),
        add_issue_label=lambda *args, **kwargs: None,
        state_dir=docs,
    )
    assert review["append_status"] == "appended"
    assert result["run"]["state"] == "BLOCKED"
    assert result["run"]["human_decisions"]["pre_implementation_review"] == "duplicate"
    assert result["run"]["human_decisions"].get("agent_ready") is None
    assert result["run"]["external_identities"].get("github_issue_number") is None


def test_callback_replay_does_not_create_duplicate_issue(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    first = _ingest_ready(tmp_path, run)
    replay = ingest_issue_ready_callback(
        f"pv1:issue:ready:{run['run_id']}",
        pending_context_path=tmp_path / "pending-issue-ready.json",
        decision_log_path=tmp_path / "issue-ready-log.json",
        message_reference={"provider": "telegram", "messageId": "601"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )
    assert replay["append_status"] == "replayed"
    created = []
    first_result = supervise_once(
        run,
        {"issue_ready_decisions": [first["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(92),
        add_issue_label=lambda *args, **kwargs: None,
    )
    created.clear()
    result = supervise_once(
        first_result["run"],
        {"issue_ready_decisions": [replay["decision"]], "fleet_status": "ACTIVE", "github_issues": [{"number": 92, "url": "https://github.com/kyamada1928/BookShelf/issues/92", "labels": ["agent:ready"], "work_item_id": run["work_item_id"], "proposal_id": run["proposal_id"], "repository": run["repository"], "title": run["pending_decision_context"]["proposal"]["title"], "body": run["work_item_id"]}]},
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(93),
        add_issue_label=lambda *args, **kwargs: None,
    )
    assert created == []
    assert result["run"]["external_identities"]["github_issue_number"] == 92


def test_conflicting_issue_ready_replay_fails_closed(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    _ingest_ready(tmp_path, run, action="ready")
    with pytest.raises(IssueReadyError, match="conflicting"):
        ingest_issue_ready_callback(
            f"pv1:issue:reject:{run['run_id']}",
            pending_context_path=tmp_path / "pending-issue-ready.json",
            decision_log_path=tmp_path / "issue-ready-log.json",
            message_reference={"provider": "telegram", "messageId": "601"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
        )


def test_wrong_run_or_work_item_fails_closed(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    context_path = tmp_path / "pending-issue-ready.json"
    _write_json(context_path, _issue_pending(run))
    with pytest.raises(IssueReadyError, match="run identity"):
        ingest_issue_ready_callback(
            "pv1:issue:ready:production-v1-20260824-008",
            pending_context_path=context_path,
            decision_log_path=tmp_path / "log.json",
            message_reference={"provider": "telegram", "messageId": "601"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
        )
    mismatched = copy.deepcopy(run)
    mismatched["work_item_id"] = "PV1-008-BOOKSHELF-EVO-012"
    with pytest.raises(IssueReadyError, match="work item"):
        execute_authorized_issue_ready(
            mismatched,
            {"result": "ready", "run_id": run["run_id"], "work_item_id": run["work_item_id"], "proposal_id": run["proposal_id"], "repository": run["repository"]},
            root=tmp_path,
            create_issue=lambda draft: _created_issue(),
            add_issue_label=lambda *args, **kwargs: None,
        )


def test_crash_after_approval_creates_issue_on_restart(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    ingested = _ingest_ready(tmp_path, run)
    created = []
    labeled = []
    with pytest.raises(IssueReadyExecutionError) as crashed:
        execute_authorized_issue_ready(
            run,
            ingested["decision"],
            root=tmp_path,
            create_issue=lambda draft: created.append(draft) or (_ for _ in ()).throw(RuntimeError("crash after approval")),
            add_issue_label=lambda *args, **kwargs: labeled.append(args),
        )
    first = {"run": crashed.value.partial_run}
    assert first["run"]["issue_ready_gate"]["approval"]["result"] == "ready"
    assert first["run"]["external_identities"].get("github_issue_number") is None
    created.clear()
    restarted = execute_authorized_issue_ready(
        first["run"],
        ingested["decision"],
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(94),
        add_issue_label=lambda repository, number, label="agent:ready": labeled.append((repository, number, label)),
    )
    assert len(created) == 1
    assert restarted["run"]["external_identities"]["github_issue_number"] == 94
    assert labeled == [("kyamada1928/BookShelf", 94, "agent:ready")]


def test_crash_after_issue_create_does_not_duplicate_issue(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    ingested = _ingest_ready(tmp_path, run)
    created = []
    labeled = []
    with pytest.raises(IssueReadyExecutionError) as crashed:
        execute_authorized_issue_ready(
            run,
            ingested["decision"],
            root=tmp_path,
            create_issue=lambda draft: created.append(draft) or _created_issue(95),
            add_issue_label=lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("crash after issue create")),
        )
    after_create = {"run": crashed.value.partial_run}
    assert after_create["run"]["external_identities"]["github_issue_number"] == 95
    assert after_create["run"]["issue_ready_gate"].get("agent_ready_label_applied") is not True
    restarted = execute_authorized_issue_ready(
        after_create["run"],
        ingested["decision"],
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(96),
        add_issue_label=lambda repository, number, label="agent:ready": labeled.append((repository, number, label)),
        observed_issues=[{"number": 95, "url": "https://github.com/kyamada1928/BookShelf/issues/95", "labels": []}],
    )
    assert len(created) == 1
    assert labeled == [("kyamada1928/BookShelf", 95, "agent:ready")]
    assert restarted["run"]["issue_ready_gate"]["agent_ready_label_applied"] is True


def test_crash_after_agent_ready_reconciles_run_state(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    ingested = _ingest_ready(tmp_path, run)
    executed = execute_authorized_issue_ready(
        run,
        ingested["decision"],
        root=tmp_path,
        create_issue=lambda draft: _created_issue(97),
        add_issue_label=lambda *args, **kwargs: None,
    )
    created = []
    result = supervise_once(
        executed["run"],
        {
            "issue_ready_decisions": [ingested["decision"]],
            "fleet_status": "ACTIVE",
            "github_issues": [
                {
                    "number": 97,
                    "url": "https://github.com/kyamada1928/BookShelf/issues/97",
                    "labels": ["agent:ready"],
                    "work_item_id": run["work_item_id"],
                    "proposal_id": run["proposal_id"],
                    "repository": run["repository"],
                    "title": run["pending_decision_context"]["proposal"]["title"],
                    "body": run["work_item_id"],
                }
            ],
        },
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or _created_issue(98),
        add_issue_label=lambda *args, **kwargs: None,
    )
    assert created == []
    assert result["run"]["state"] == "AGENT_READY"
    assert result["run"]["human_decisions"]["agent_ready"] == "approved"


def test_write_and_merge_remain_isolated_after_issue_ready(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    ingested = _ingest_ready(tmp_path, run)
    result = supervise_once(
        run,
        {"issue_ready_decisions": [ingested["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: _created_issue(99),
        add_issue_label=lambda *args, **kwargs: None,
    )
    assert result["run"]["authority"]["implementation_write_approved"] is False
    assert result["run"]["authority"]["auto_merge_allowed"] is False
    assert result["run"]["human_decisions"].get("final_merge") is None
    later = supervise_once(
        result["run"],
        {"koki_agent_kit": {"write_approval": "approved", "implementation_running": True}, "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: (_ for _ in ()).throw(AssertionError("write path must not create Issue")),
    )
    assert later["run"]["last_observed_external_state"]["write_approval"] == "approved"
    assert later["run"]["human_decisions"].get("final_merge") is None
    assert later["run"]["authority"]["auto_merge_allowed"] is False


def test_telegram_only_simulated_loop_keeps_four_gates(tmp_path):
    run = advance_run(_existing_run())
    run["pending_decision_context"] = _pending_context(run)
    after_product = supervise_once(
        run,
        {"product_decisions": [{"decision_id": "DEC-PV1-009-PRODUCT-001", "result": "selected", "source_run": run["run_id"]}], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: (_ for _ in ()).throw(AssertionError("product approval must not create Issue")),
    )["run"]
    sends = []
    sent = maybe_send_issue_ready_prompt(after_product, root=tmp_path, state_dir=tmp_path, sender=lambda prompt: sends.append(prompt) or {"provider": "telegram", "messageId": "610"})
    replay_send = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=lambda prompt: sends.append(prompt) or {"provider": "telegram", "messageId": "611"})
    assert len(sends) == 1
    assert replay_send["send_status"] == "already_sent"
    assert "gh " not in sends[0]["text"]
    ingested = ingest_callback_event(
        f"pv1:issue:ready:{after_product['run_id']}",
        pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
        decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
        output_path=tmp_path / "production-v1-issue-ready-callback.json",
        message_reference={"provider": "telegram", "messageId": "610"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )
    after_ready = supervise_once(
        sent["run"],
        {"issue_ready_decisions": [ingested["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: _created_issue(100),
        add_issue_label=lambda *args, **kwargs: None,
    )["run"]
    assert after_ready["state"] == "AGENT_READY"
    assert after_ready["human_decisions"]["product"] == "selected"
    assert after_ready["human_decisions"]["agent_ready"] == "approved"
    assert after_ready["human_decisions"].get("final_merge") is None
    after_write = supervise_once(after_ready, {"koki_agent_kit": {"write_approval": "approved"}, "pull_request": {"number": 44, "state": "OPEN", "head_sha": "abc123"}}, root=tmp_path)["run"]
    assert after_write["state"] == "WAITING_FINAL_MERGE"
    assert after_write["pending_gate"]["interface"] == "Telegram inline button"
    assert after_write["human_decisions"].get("final_merge") is None
    merged = supervise_once(
        after_write,
        {"merge_approval": {"approved": True, "pr_number": 44}, "pull_request": {"number": 44, "state": "MERGED", "head_sha": "abc123"}, "agent_done": True},
    )["run"]
    assert merged["state"] == "COMPLETE"
    assert merged["human_decisions"]["final_merge"] == "approved"


def test_pv1_product_alias_does_not_create_issue(tmp_path):
    context = {
        "trial_id": "production-v1-20260824-009",
        "run_id": "production-v1-20260824-009",
        "source_run": "production-v1-20260824-009",
        "decision_id": "DEC-PV1-009-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "work_item_id": "PV1-009-BOOKSHELF-EVO-013",
        "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": "PV1-EVO-013", "repository": "kyamada1928/BookShelf"},
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {"proposal_id": "PV1-EVO-013", "title": "Improve BookShelf"},
        "repository": {"full_name": "kyamada1928/BookShelf"},
        "observed_at": "2026-09-05T00:00:00Z",
    }
    result = ingest_callback_event(
        "pv1:product:approve:DEC-PV1-009-PRODUCT-001",
        pending_context_path=_write_json(tmp_path / "pending.json", context),
        decision_log_path=tmp_path / "m8-log.json",
        message_reference={"provider": "telegram", "messageId": "500"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )
    assert result["decision"]["result"] == "selected"
    assert result["decision"]["authorities"]["agent_ready_allowed"] is False
    assert result["decision"]["authorities"]["implementation_write_approved"] is False


def test_ak_write_callback_is_rejected_by_foundry_ingress(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    _write_json(tmp_path / "pending-issue-ready.json", _issue_pending(run))
    with pytest.raises((IngressError, IssueReadyError, ValueError)):
        ingest_callback_event(
            "ak:opaqueWriteToken",
            pending_context_path=tmp_path / "pending-issue-ready.json",
            decision_log_path=tmp_path / "log.json",
        )


def test_parse_pv1_issue_callback_namespaces():
    parsed = parse_pv1_issue_callback("pv1:issue:ready:production-v1-20260824-009")
    assert parsed == {"namespace": "pv1:issue", "action": "ready", "run_id": "production-v1-20260824-009"}
    with pytest.raises(IssueReadyError):
        parse_pv1_issue_callback("m8:v1:approve:DEC-1")
    with pytest.raises(IssueReadyError):
        parse_pv1_issue_callback("ak:opaque")


def _live_009_pending(run, *, message_id="594", sender_id="8000000001"):
    pending = _issue_pending(run)
    pending["telegram"] = {"provider": "telegram", "messageId": message_id, "sender_id": sender_id}
    return pending


def test_live_2026_09_05_callback_ingests_ready_with_message_and_sender_binding(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    context_path = tmp_path / "pending-issue-ready.json"
    log_path = tmp_path / "issue-ready-log.json"
    _write_json(context_path, _live_009_pending(run))
    _write_json(log_path, [])
    result = ingest_issue_ready_callback(
        "pv1:issue:ready:production-v1-20260824-009",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "594"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at="2026-09-05T11:47:48Z",
    )
    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "ready"
    assert result["decision"]["authorities"]["github_issue_create_authorized"] is True
    assert result["decision"]["authorities"]["agent_ready_authorized"] is True
    assert result["decision"]["authorities"]["write_approval_granted"] is False
    assert result["decision"]["authorities"]["merge_approval_granted"] is False
    replay = ingest_issue_ready_callback(
        "pv1:issue:ready:production-v1-20260824-009",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "594"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at="2026-09-05T11:47:48Z",
    )
    assert replay["append_status"] == "replayed"


def test_wrong_sender_or_message_fails_closed(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    context_path = tmp_path / "pending-issue-ready.json"
    log_path = tmp_path / "issue-ready-log.json"
    _write_json(context_path, _live_009_pending(run))
    _write_json(log_path, [])
    with pytest.raises(IssueReadyError, match="sender"):
        ingest_issue_ready_callback(
            "pv1:issue:ready:production-v1-20260824-009",
            pending_context_path=context_path,
            decision_log_path=log_path,
            message_reference={"provider": "telegram", "messageId": "594"},
            human_actor={"kind": "telegram_user", "id": "0000000000"},
        )
    with pytest.raises(IssueReadyError, match="message"):
        ingest_issue_ready_callback(
            "pv1:issue:ready:production-v1-20260824-009",
            pending_context_path=context_path,
            decision_log_path=log_path,
            message_reference={"provider": "telegram", "messageId": "100000000000000003"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
        )
    with pytest.raises(IssueReadyError, match="run identity"):
        ingest_issue_ready_callback(
            "pv1:issue:ready:production-v1-20260824-008",
            pending_context_path=context_path,
            decision_log_path=log_path,
            message_reference={"provider": "telegram", "messageId": "594"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
        )


def test_issue_review_pending_binds_telegram_message_and_sender(tmp_path):
    run = _waiting_issue_ready_run(tmp_path)
    sent = maybe_send_issue_ready_prompt(
        run,
        root=tmp_path,
        state_dir=tmp_path,
        sender=lambda prompt: {"provider": "telegram", "messageId": "594", "sender_id": "8000000001"},
    )
    pending = json.loads((tmp_path / "production-v1-current-pending-issue-ready-context.json").read_text(encoding="utf-8"))
    assert sent["send_status"] == "sent"
    assert pending["telegram"] == {"provider": "telegram", "messageId": "594", "sender_id": "8000000001"}


def _waiting_010_with_replacement(tmp_path):
    run = advance_run(_existing_run("production-v1-20260824-010", "PV1-010-BOOKSHELF-EVO-014", "PV1-EVO-014"))
    context = _pending_context(run)
    context["decision_id"] = "DEC-PV1-010-PRODUCT-001"
    context["proposal"]["proposal_id"] = "PV1-EVO-014"
    context["proposal"]["problem_opportunity"] = "Follow relationships are listed as unimplemented"
    context["proposal"]["title"] = "Improve BookShelf: Follow relationships are listed as unimplemented"
    context["target"]["proposal_id"] = "PV1-EVO-014"
    run["pending_decision_context"] = context
    run = supervise_once(
        run,
        {"product_decisions": [{"decision_id": "DEC-PV1-010-PRODUCT-001", "result": "selected", "source_run": run["run_id"]}], "fleet_status": "ACTIVE"},
        root=tmp_path,
    )["run"]
    run["issue_ready_gate"] = {
        "telegram_send_state": "sent",
        "telegram": {"provider": "telegram", "messageId": "613", "sender_id": "8000000001"},
    }
    return maybe_send_issue_ready_prompt(
        run,
        root=tmp_path,
        state_dir=tmp_path,
        sender=lambda prompt: {"provider": "telegram", "messageId": "617", "sender_id": "8000000001"},
    )["run"]


def _ingest_617(tmp_path, *, message_id="617", sender="8000000001", callback=None):
    return ingest_callback_event(
        callback or "pv1:issue:ready:production-v1-20260824-010",
        pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
        decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
        message_reference={"provider": "telegram", "messageId": message_id},
        human_actor={"kind": "telegram_user", "id": sender},
        state_dir=tmp_path,
    )


def test_waiting_agent_ready_with_active_617_is_accepted(tmp_path):
    run = _waiting_010_with_replacement(tmp_path)
    assert run["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert run["pending_gate"]["gate"] == "agent_ready_confirmation"
    result = _ingest_617(tmp_path)
    assert result["append_status"] == "appended"
    assert result["ack"] == "Ready approved"
    assert result["decision"]["result"] == "ready"
    assert result["decision"]["authorities"]["write_approval_granted"] is False


def test_missing_pending_human_gate_is_reconciled_and_617_remains_valid(tmp_path):
    run = _waiting_010_with_replacement(tmp_path)
    run["pending_gate"] = None
    restored = reconcile_waiting_agent_ready_gate(run)
    save_state(restored, tmp_path / "production-v1-run-010-state.json")
    ticked = supervise_once(restored, {"fleet_status": "ACTIVE"}, root=tmp_path)
    assert ticked["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert ticked["run"]["pending_gate"]["gate"] == "agent_ready_confirmation"
    status = supervisor_status(tmp_path, launch_agent_running=False, pid_file=tmp_path / "missing.pid")
    assert status["pending_human_gate"] == "agent_ready_confirmation"
    result = _ingest_617(tmp_path)
    assert result["append_status"] == "appended"
    assert result["ack"] == "Ready approved"


def test_supervisor_tick_does_not_clear_pending_issue_ready_gate(tmp_path):
    run = _waiting_010_with_replacement(tmp_path)
    save_state(run, tmp_path / "production-v1-run-010-state.json")
    first = supervise_once(run, {"fleet_status": "ACTIVE"}, root=tmp_path)
    second = supervise_once(first["run"], {"fleet_status": "ACTIVE"}, root=tmp_path)
    assert first["run"]["pending_gate"]["gate"] == "agent_ready_confirmation"
    assert second["run"]["pending_gate"]["gate"] == "agent_ready_confirmation"
    assert first["run"]["state"] == second["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert first["run"]["issue_ready_gate"]["telegram"]["messageId"] == "617"


def test_restart_preserves_617_validity(tmp_path):
    run = _waiting_010_with_replacement(tmp_path)
    path = tmp_path / "production-v1-run-010-state.json"
    save_state(run, path)
    reloaded = json.loads(path.read_text(encoding="utf-8"))
    reloaded["pending_gate"] = None
    restored = reconcile_waiting_agent_ready_gate(reloaded)
    save_state(restored, path)
    result = _ingest_617(tmp_path)
    assert result["append_status"] == "appended"
    assert restored["pending_gate"]["gate"] == "agent_ready_confirmation"


def test_live_pending_allowlist_still_rejects_superseded_613(tmp_path):
    run = _waiting_010_with_replacement(tmp_path)
    pending_path = tmp_path / "production-v1-current-pending-issue-ready-context.json"
    pending = json.loads(pending_path.read_text(encoding="utf-8"))
    pending["accepted_message_ids"] = ["613", "617"]
    pending["superseded_telegram"] = run["issue_ready_gate"]["superseded_telegram"]
    pending["telegram"] = run["issue_ready_gate"]["telegram"]
    pending_path.write_text(json.dumps(pending), encoding="utf-8")
    with pytest.raises(IssueReadyError, match="message"):
        ingest_issue_ready_callback(
            "pv1:issue:ready:production-v1-20260824-010",
            pending_context_path=pending_path,
            decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
            message_reference={"provider": "telegram", "messageId": "613"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
            state_dir=tmp_path,
        )
    result = ingest_issue_ready_callback(
        "pv1:issue:ready:production-v1-20260824-010",
        pending_context_path=pending_path,
        decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
        message_reference={"provider": "telegram", "messageId": "617"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        state_dir=tmp_path,
    )
    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "ready"


def test_wrong_message_id_on_617_fails_closed(tmp_path):
    _waiting_010_with_replacement(tmp_path)
    with pytest.raises(IngressError, match="message"):
        _ingest_617(tmp_path, message_id="999")


def test_wrong_sender_on_617_fails_closed(tmp_path):
    _waiting_010_with_replacement(tmp_path)
    with pytest.raises(IngressError, match="sender"):
        _ingest_617(tmp_path, sender="0000000000")


def test_wrong_run_on_617_fails_closed(tmp_path):
    _waiting_010_with_replacement(tmp_path)
    with pytest.raises(IngressError):
        _ingest_617(tmp_path, callback="pv1:issue:ready:production-v1-20260824-009")


def test_conflicting_terminal_issue_ready_fails_closed(tmp_path):
    _waiting_010_with_replacement(tmp_path)
    _ingest_617(tmp_path)
    with pytest.raises(IngressError, match="conflict"):
        ingest_callback_event(
            "pv1:issue:reject:production-v1-20260824-010",
            pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
            decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
            message_reference={"provider": "telegram", "messageId": "617"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
            state_dir=tmp_path,
        )


def test_replay_after_ready_is_already_processed(tmp_path):
    _waiting_010_with_replacement(tmp_path)
    first = _ingest_617(tmp_path)
    replay = _ingest_617(tmp_path)
    assert first["append_status"] == "appended"
    assert replay["append_status"] == "replayed"
    assert replay["ack"] == "Already processed"


def test_successful_617_creates_issue_and_agent_ready_once(tmp_path):
    run = _waiting_010_with_replacement(tmp_path)
    ingested = _ingest_617(tmp_path)
    created = []
    labeled = []
    first = supervise_once(
        run,
        {"issue_ready_decisions": [ingested["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or {"number": 101, "url": "https://github.com/kyamada1928/BookShelf/issues/101"},
        add_issue_label=lambda repository, number, label="agent:ready": labeled.append((repository, number, label)),
    )
    second = supervise_once(
        first["run"],
        {
            "issue_ready_decisions": [ingested["decision"]],
            "fleet_status": "ACTIVE",
            "github_issues": [
                {
                    "number": 101,
                    "url": "https://github.com/kyamada1928/BookShelf/issues/101",
                    "labels": ["agent:ready"],
                    "work_item_id": run["work_item_id"],
                    "proposal_id": run["proposal_id"],
                    "repository": run["repository"],
                    "title": "Improve BookShelf: Follow relationships are listed as unimplemented",
                    "body": run["work_item_id"],
                }
            ],
        },
        root=tmp_path,
        create_issue=lambda draft: created.append(draft) or {"number": 101, "url": "https://github.com/kyamada1928/BookShelf/issues/101"},
        add_issue_label=lambda repository, number, label="agent:ready": labeled.append((repository, number, label)),
    )
    assert len(created) == 1
    assert labeled == [("kyamada1928/BookShelf", 101, "agent:ready")]
    assert first["run"]["human_decisions"]["agent_ready"] == "approved"
    assert first["run"]["external_identities"]["github_issue_number"] == 101
    assert first["run"]["authority"]["implementation_write_approved"] is False
    assert second["run"]["external_identities"]["github_issue_number"] == 101
    assert second["run"]["state"] == "AGENT_READY"


def test_callback_ingress_import_does_not_require_jsonschema():
    import sys

    for name in (
        "jsonschema",
        "scripts.github_issue_adapter",
        "scripts.common_handoff",
        "scripts.production_v1_issue_ready",
        "scripts.m8_callback_ingress",
    ):
        sys.modules.pop(name, None)
    import scripts.m8_callback_ingress as ingress

    assert "jsonschema" not in sys.modules
    assert "scripts.common_handoff" not in sys.modules
    assert "scripts.github_issue_adapter" not in sys.modules
    assert ingress.ingest_callback_event is not None
