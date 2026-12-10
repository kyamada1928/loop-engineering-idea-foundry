import json
from datetime import datetime, timedelta, timezone

from scripts.m8_callback_ingress import ingest_callback_event, ingest_text_reply_event
from scripts.production_v1_continuous_loop import _attempt_pending_decision_send
from scripts.production_v1_issue_ready import maybe_send_issue_ready_prompt
from scripts.production_v1_runner import advance_run, create_run, save_state
from scripts.production_v1_supervisor import supervise_once
from scripts.production_v1_telegram_ledger import load_ledger, record_telegram_notification


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _run():
    return create_run(
        run_id="production-v1-20260824-010",
        run_type="existing-project",
        work_item_id="PV1-010-BOOKSHELF-EVO-014",
        repository="kyamada1928/BookShelf",
        product_id="bookshelf",
        proposal_id="PV1-EVO-014",
    )


def _product_context(run):
    return {
        "decision_id": "DEC-PV1-010-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {
            "proposal_id": run["proposal_id"],
            "title": "Follow graph",
            "objective": "Define the smallest follow-graph contract.",
            "proposed_change": "Define the smallest follow-graph contract.",
            "problem_opportunity": "Follow relationships are listed as unimplemented",
            "risks": ["Social graph scope is unspecified"],
            "dependencies": ["README.md#未実装"],
        },
        "repository": {"full_name": run["repository"]},
        "target": {
            "track": "existing-product",
            "product_id": "bookshelf",
            "proposal_id": run["proposal_id"],
            "repository": run["repository"],
        },
        "observed_at": "2026-09-05T13:48:45Z",
    }


class FakeClock:
    def __init__(self, start="2026-09-05T13:48:45Z"):
        self.now = datetime.fromisoformat(start.replace("Z", "+00:00"))

    def iso(self):
        return self.now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)
        return self.iso()


class FakeTelegram:
    def __init__(self):
        self.messages = []
        self.next_id = 608
        self.callbacks = []

    def send(self, prompt):
        message_id = str(self.next_id)
        self.next_id += 1
        record = {"messageId": message_id, "provider": "telegram", "sender_id": "8000000001", "prompt": prompt}
        self.messages.append(record)
        return {"provider": "telegram", "messageId": message_id, "sender_id": "8000000001"}


def test_four_gate_button_loop_exactly_once_with_24h_lifetime(tmp_path):
    clock = FakeClock()
    telegram = FakeTelegram()
    run = advance_run(_run())
    context = _product_context(run)
    run["pending_decision_context"] = context
    docs = tmp_path
    _write_json(docs / "production-v1-current-pending-decision-context.json", context)
    _write_json(docs / "m8-telegram-product-decisions-log.json", [])
    loop_state = {
        "pending_decision": {
            "decision_id": context["decision_id"],
            "run_id": run["run_id"],
            "telegram_send_state": "not_attempted",
        }
    }
    prompt = {"text": "product", "presentation": {"blocks": [{"type": "buttons", "buttons": [{"value": f"m8:v1:approve:{context['decision_id']}"}]}]}}
    _attempt_pending_decision_send(docs, loop_state, prompt, sender=telegram.send)
    assert [item["messageId"] for item in telegram.messages] == ["608"]
    ledger = load_ledger(docs / "production-v1-telegram-notification-ledger.json")
    assert ledger["notifications"][0]["telegram"]["message_id"] == "608"
    assert ledger["notifications"][0]["status"] == "pending"

    later = clock.advance(hours=24)
    product = ingest_callback_event(
        f"m8:v1:approve:{context['decision_id']}",
        pending_context_path=docs / "production-v1-current-pending-decision-context.json",
        decision_log_path=docs / "m8-telegram-product-decisions-log.json",
        message_reference={"provider": "telegram", "messageId": "608"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at=later,
        state_dir=docs,
    )
    assert product["append_status"] == "appended"
    assert product["ack"] == "Approved"
    replay = ingest_callback_event(
        f"m8:v1:approve:{context['decision_id']}",
        pending_context_path=docs / "production-v1-current-pending-decision-context.json",
        decision_log_path=docs / "m8-telegram-product-decisions-log.json",
        message_reference={"provider": "telegram", "messageId": "608"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at=clock.advance(minutes=5),
        state_dir=docs,
    )
    assert replay["append_status"] == "replayed"
    assert replay["ack"] == "Already processed"

    after_product = supervise_once(
        run,
        {"product_decisions": [product["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: (_ for _ in ()).throw(AssertionError("product must not create Issue")),
    )["run"]
    assert after_product["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    sent = maybe_send_issue_ready_prompt(after_product, root=tmp_path, state_dir=docs, sender=telegram.send)
    again = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=docs, sender=telegram.send)
    assert [item["messageId"] for item in telegram.messages] == ["608", "609"]
    assert again["send_status"] == "already_sent"

    ready = ingest_callback_event(
        f"pv1:issue:ready:{run['run_id']}",
        pending_context_path=docs / "production-v1-current-pending-issue-ready-context.json",
        decision_log_path=docs / "production-v1-issue-ready-decisions-log.json",
        message_reference={"provider": "telegram", "messageId": "609"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at=clock.advance(hours=12),
        state_dir=docs,
    )
    assert ready["append_status"] == "appended"
    assert ready["ack"] == "Ready approved"
    assert ready["decision"]["authorities"]["write_approval_granted"] is False
    assert ready["decision"]["authorities"]["merge_approval_granted"] is False

    after_ready = supervise_once(
        sent["run"],
        {"issue_ready_decisions": [ready["decision"]], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: {"number": 43, "url": "https://github.com/kyamada1928/BookShelf/issues/43"},
        add_issue_label=lambda *args, **kwargs: None,
    )["run"]
    assert after_ready["human_decisions"]["agent_ready"] == "approved"
    assert after_ready["authority"]["implementation_write_approved"] is False
    after_write = supervise_once(
        after_ready,
        {"koki_agent_kit": {"write_approval": "approved"}, "pull_request": {"number": 44, "state": "OPEN", "head_sha": "abc123"}},
        root=tmp_path,
    )["run"]
    assert after_write["state"] == "WAITING_FINAL_MERGE"
    merged = supervise_once(
        after_write,
        {"merge_approval": {"approved": True, "pr_number": 44}, "pull_request": {"number": 44, "state": "MERGED", "head_sha": "abc123"}, "agent_done": True},
    )["run"]
    assert merged["state"] == "COMPLETE"
    assert merged["human_decisions"]["final_merge"] == "approved"
    notifications = load_ledger(docs / "production-v1-telegram-notification-ledger.json")["notifications"]
    assert [item["gate"] for item in notifications] == ["product", "issue_ready"]
    assert all(item["status"] != "pending" or item["gate"] not in {"product"} for item in notifications)


def test_wrong_sender_or_message_fails_closed_without_authority(tmp_path):
    run = advance_run(_run())
    context = _product_context(run)
    context_path = _write_json(tmp_path / "pending.json", context)
    log_path = _write_json(tmp_path / "log.json", [])
    record_telegram_notification(
        tmp_path / "production-v1-telegram-notification-ledger.json",
        gate="product",
        run_id=run["run_id"],
        decision_id=context["decision_id"],
        work_item_id=run["work_item_id"],
        proposal_id=run["proposal_id"],
        repository=run["repository"],
        telegram={"message_id": "608", "allowed_sender_id": "8000000001"},
        sent_at="2026-09-05T13:48:45Z",
        pending_context_path=str(context_path),
    )
    try:
        ingest_callback_event(
            f"m8:v1:approve:{context['decision_id']}",
            pending_context_path=context_path,
            decision_log_path=log_path,
            message_reference={"provider": "telegram", "messageId": "608"},
            human_actor={"kind": "telegram_user", "id": "999"},
            state_dir=tmp_path,
        )
        raised = False
    except Exception as exc:
        raised = True
        assert "sender" in str(exc).lower()
    assert raised
    try:
        ingest_callback_event(
            f"m8:v1:approve:{context['decision_id']}",
            pending_context_path=context_path,
            decision_log_path=log_path,
            message_reference={"provider": "telegram", "messageId": "999"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
            state_dir=tmp_path,
        )
        raised = False
    except Exception as exc:
        raised = True
        assert "message" in str(exc).lower()
    assert raised
    assert json.loads(log_path.read_text(encoding="utf-8")) == []


def test_unrelated_later_notification_does_not_expire_pending_product_button(tmp_path):
    run = advance_run(_run())
    context = _product_context(run)
    context_path = _write_json(tmp_path / "pending.json", context)
    log_path = _write_json(tmp_path / "log.json", [])
    ledger_path = tmp_path / "production-v1-telegram-notification-ledger.json"
    record_telegram_notification(
        ledger_path,
        gate="product",
        run_id=run["run_id"],
        decision_id=context["decision_id"],
        work_item_id=run["work_item_id"],
        proposal_id=run["proposal_id"],
        repository=run["repository"],
        telegram={"message_id": "608", "allowed_sender_id": "8000000001"},
        sent_at="2026-09-05T13:48:45Z",
        pending_context_path=str(context_path),
    )
    record_telegram_notification(
        ledger_path,
        gate="issue_ready",
        run_id="production-v1-20260824-009",
        decision_id="DEC-PV1-ISSUE-READY-production-v1-20260824-009",
        work_item_id="PV1-009-BOOKSHELF-EVO-013",
        proposal_id="PV1-EVO-013",
        repository=run["repository"],
        telegram={"message_id": "594", "allowed_sender_id": "8000000001"},
        sent_at="2026-09-05T13:20:00Z",
    )
    result = ingest_callback_event(
        f"m8:v1:approve:{context['decision_id']}",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "608"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at="2026-09-06T13:48:45Z",
        state_dir=tmp_path,
    )
    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "selected"


def test_emergency_text_reply_cannot_approve_write_or_merge(tmp_path):
    run = advance_run(_run())
    context = _product_context(run)
    context_path = _write_json(tmp_path / "pending.json", context)
    log_path = _write_json(tmp_path / "log.json", [])
    record_telegram_notification(
        tmp_path / "production-v1-telegram-notification-ledger.json",
        gate="product",
        run_id=run["run_id"],
        decision_id=context["decision_id"],
        work_item_id=run["work_item_id"],
        proposal_id=run["proposal_id"],
        repository=run["repository"],
        telegram={"message_id": "608", "allowed_sender_id": "8000000001"},
        sent_at="2026-09-05T13:48:45Z",
        pending_context_path=str(context_path),
    )
    result = ingest_text_reply_event(
        text="承認",
        reply_to_message_id="608",
        sender_id="8000000001",
        pending_context_path=context_path,
        decision_log_path=log_path,
        state_dir=tmp_path,
    )
    assert result["decision"]["result"] == "selected"
    assert result["decision"]["authorities"]["implementation_write_approved"] is False
    assert result["decision"]["authorities"]["agent_ready_allowed"] is False
    assert result["decision"]["provenance"]["clean_run_eligible"] is False
