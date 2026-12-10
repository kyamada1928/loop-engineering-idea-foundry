import json

import pytest

from scripts.m8_callback_ingress import IngressError, ingest_callback_event, load_product_decision_observations


def _context(decision_id="DEC-PV1-003-PRODUCT-001"):
    return {
        "trial_id": "production-v1-20260824-003",
        "run_id": "production-v1-20260824-003",
        "source_run": "production-v1-20260824-003",
        "decision_id": decision_id,
        "decision_type": "existing_product_improvement_selection",
        "work_item_id": "PV1-003-BOOKSHELF-EVO-007",
        "target": {
            "track": "existing-product",
            "product_id": "bookshelf",
            "proposal_id": "PV1-EVO-007",
            "repository": "kyamada1928/BookShelf",
        },
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {"proposal_id": "PV1-EVO-007", "title": "Improve BookShelf"},
        "repository": {"full_name": "kyamada1928/BookShelf"},
        "observed_at": "2026-08-24T00:00:00Z",
    }


def _write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def test_callback_ingress_appends_bound_product_decision(tmp_path):
    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    closeout_path = tmp_path / "closeout.json"
    _write_json(context_path, _context())
    _write_json(log_path, [])

    result = ingest_callback_event(
        "m8:v1:approve:DEC-PV1-003-PRODUCT-001",
        pending_context_path=context_path,
        decision_log_path=log_path,
        output_path=closeout_path,
        message_reference={"provider": "telegram", "messageId": "518"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )

    log = json.loads(log_path.read_text(encoding="utf-8"))
    assert result["append_status"] == "appended"
    assert len(log) == 1
    assert log[0]["decision_id"] == "DEC-PV1-003-PRODUCT-001"
    assert log[0]["result"] == "selected"
    assert log[0]["source_run"] == "production-v1-20260824-003"
    assert log[0]["target"]["proposal_id"] == "PV1-EVO-007"
    assert log[0]["work_item_id"] == "PV1-003-BOOKSHELF-EVO-007"
    assert log[0]["authorities"]["implementation_write_approved"] is False
    assert log[0]["authorities"]["agent_ready_allowed"] is False
    assert json.loads(closeout_path.read_text(encoding="utf-8"))["decision"]["effective"] is True


def test_unrelated_callback_fails_closed(tmp_path):
    context_path = tmp_path / "pending.json"
    _write_json(context_path, _context())

    with pytest.raises(IngressError, match="unknown decision_id"):
        ingest_callback_event(
            "m8:v1:approve:DEC-OTHER",
            pending_context_path=context_path,
            decision_log_path=tmp_path / "log.json",
        )


def test_duplicate_callback_is_idempotent(tmp_path):
    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    _write_json(context_path, _context())
    _write_json(log_path, [])

    ingest_callback_event(
        "m8:v1:approve:DEC-PV1-003-PRODUCT-001",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "518"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )
    replay = ingest_callback_event(
        "m8:v1:approve:DEC-PV1-003-PRODUCT-001",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "518"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )

    assert replay["append_status"] == "replayed"
    assert len(json.loads(log_path.read_text(encoding="utf-8"))) == 1


def test_conflicting_callback_fails_closed(tmp_path):
    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    _write_json(context_path, _context())
    _write_json(log_path, [])

    ingest_callback_event(
        "m8:v1:approve:DEC-PV1-003-PRODUCT-001",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "518"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )

    with pytest.raises(ValueError, match="conflicting duplicate decision"):
        ingest_callback_event(
            "m8:v1:reject:DEC-PV1-003-PRODUCT-001",
            pending_context_path=context_path,
            decision_log_path=log_path,
            message_reference={"provider": "telegram", "messageId": "518"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
        )


def test_persisted_context_required(tmp_path):
    with pytest.raises(IngressError, match="pending context is required"):
        ingest_callback_event(
            "m8:v1:approve:DEC-PV1-003-PRODUCT-001",
            pending_context_path=tmp_path / "missing.json",
            decision_log_path=tmp_path / "log.json",
        )


def test_callback_data_cannot_escalate_authority_or_override_binding(tmp_path):
    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    _write_json(context_path, _context())
    _write_json(log_path, [])

    result = ingest_callback_event(
        "m8:v1:approve:DEC-PV1-003-PRODUCT-001:repository=evil/repo:agent_ready=true:write=true:merge=true",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "518"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
    )

    decision = result["decision"]
    assert decision["target"]["repository"] == "kyamada1928/BookShelf"
    assert decision["proposal"]["proposal_id"] == "PV1-EVO-007"
    assert decision["work_item_id"] == "PV1-003-BOOKSHELF-EVO-007"
    assert decision["authorities"]["implementation_write_approved"] is False
    assert decision["authorities"]["agent_ready_allowed"] is False
    assert decision["authorities"].get("auto_merge_allowed") is None


def test_load_product_decision_observations_filters_valid_decisions(tmp_path):
    log_path = tmp_path / "log.json"
    _write_json(log_path, [{"not": "a decision"}, {**_context(), "result": "selected", "human_actor": {"kind": "telegram_user"}, "provenance": {"transport": "telegram"}}])

    observations = load_product_decision_observations(log_path)

    assert observations["product_decisions"][0]["decision_id"] == "DEC-PV1-003-PRODUCT-001"


def test_product_callback_is_accepted_24_hours_later_while_still_pending(tmp_path):
    from scripts.m8_callback_ingress import ingest_callback_event
    from scripts.production_v1_telegram_ledger import record_telegram_notification

    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    ledger_path = tmp_path / "ledger.json"
    _write_json(context_path, _context())
    _write_json(log_path, [])
    record_telegram_notification(
        ledger_path,
        gate="product",
        run_id="production-v1-20260824-003",
        decision_id="DEC-PV1-003-PRODUCT-001",
        work_item_id="PV1-003-BOOKSHELF-EVO-007",
        proposal_id="PV1-EVO-007",
        repository="kyamada1928/BookShelf",
        telegram={"message_id": "608", "chat_id": "8000000001", "allowed_sender_id": "8000000001"},
        sent_at="2026-09-05T13:48:45Z",
        pending_context_path=str(context_path),
    )

    result = ingest_callback_event(
        "m8:v1:approve:DEC-PV1-003-PRODUCT-001",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "608"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        observed_at="2026-09-06T13:48:45Z",
        state_dir=tmp_path,
        ledger_path=ledger_path,
    )

    assert result["append_status"] == "appended"
    assert result["ack"] == "Approved"
    assert result["decision"]["result"] == "selected"


def test_ledger_keeps_older_pending_product_valid_when_current_pending_changes(tmp_path):
    from scripts.m8_callback_ingress import ingest_callback_event
    from scripts.production_v1_telegram_ledger import record_telegram_notification

    old_context = tmp_path / "old-pending.json"
    current_context = tmp_path / "current-pending.json"
    log_path = tmp_path / "log.json"
    ledger_path = tmp_path / "ledger.json"
    _write_json(old_context, _context("DEC-PV1-010-PRODUCT-001"))
    current = _context("DEC-PV1-011-PRODUCT-001")
    current["source_run"] = "production-v1-20260824-011"
    current["run_id"] = "production-v1-20260824-011"
    current["work_item_id"] = "PV1-011-BOOKSHELF-EVO-015"
    current["target"]["proposal_id"] = "PV1-EVO-015"
    _write_json(current_context, current)
    _write_json(log_path, [])
    record_telegram_notification(
        ledger_path,
        gate="product",
        run_id="production-v1-20260824-003",
        decision_id="DEC-PV1-010-PRODUCT-001",
        work_item_id="PV1-003-BOOKSHELF-EVO-007",
        proposal_id="PV1-EVO-007",
        repository="kyamada1928/BookShelf",
        telegram={"message_id": "608", "allowed_sender_id": "8000000001"},
        sent_at="2026-09-05T13:48:45Z",
        pending_context_path=str(old_context),
    )

    result = ingest_callback_event(
        "m8:v1:approve:DEC-PV1-010-PRODUCT-001",
        pending_context_path=current_context,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "608"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        state_dir=tmp_path,
        ledger_path=ledger_path,
    )

    assert result["append_status"] == "appended"
    assert result["decision"]["decision_id"] == "DEC-PV1-010-PRODUCT-001"


def test_emergency_text_reply_selects_bound_product_and_marks_clean_run_ineligible(tmp_path):
    from scripts.m8_callback_ingress import ingest_text_reply_event
    from scripts.production_v1_telegram_ledger import record_telegram_notification

    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    ledger_path = tmp_path / "ledger.json"
    context = _context("DEC-PV1-010-PRODUCT-001")
    context["source_run"] = "production-v1-20260824-010"
    context["run_id"] = "production-v1-20260824-010"
    context["work_item_id"] = "PV1-010-BOOKSHELF-EVO-014"
    context["target"]["proposal_id"] = "PV1-EVO-014"
    context["proposal"]["proposal_id"] = "PV1-EVO-014"
    _write_json(context_path, context)
    _write_json(log_path, [])
    record_telegram_notification(
        ledger_path,
        gate="product",
        run_id="production-v1-20260824-010",
        decision_id="DEC-PV1-010-PRODUCT-001",
        work_item_id="PV1-010-BOOKSHELF-EVO-014",
        proposal_id="PV1-EVO-014",
        repository="kyamada1928/BookShelf",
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
        observed_at="2026-09-05T13:52:05Z",
        state_dir=tmp_path,
        ledger_path=ledger_path,
    )

    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "selected"
    assert result["decision"]["target"]["proposal_id"] == "PV1-EVO-014"
    assert result["decision"]["provenance"]["raw_response_classification"] == "emergency_text_reply"
    assert result["decision"]["provenance"]["clean_run_eligible"] is False
    assert result["ack"] == "Approved"


def test_emergency_text_reply_does_not_escalate_product_text_to_issue_ready(tmp_path):
    from scripts.m8_callback_ingress import IngressError, ingest_text_reply_event
    from scripts.production_v1_telegram_ledger import record_telegram_notification

    context_path = tmp_path / "pending.json"
    log_path = tmp_path / "log.json"
    ledger_path = tmp_path / "ledger.json"
    _write_json(context_path, _context("DEC-PV1-010-PRODUCT-001"))
    _write_json(log_path, [])
    record_telegram_notification(
        ledger_path,
        gate="issue_ready",
        run_id="production-v1-20260824-010",
        decision_id="DEC-PV1-ISSUE-READY-production-v1-20260824-010",
        work_item_id="PV1-010-BOOKSHELF-EVO-014",
        proposal_id="PV1-EVO-014",
        repository="kyamada1928/BookShelf",
        telegram={"message_id": "610", "allowed_sender_id": "8000000001"},
        sent_at="2026-09-05T14:00:00Z",
    )

    with pytest.raises(IngressError, match="gate mismatch|Issue Ready|not a product"):
        ingest_text_reply_event(
            text="承認",
            reply_to_message_id="610",
            sender_id="8000000001",
            pending_context_path=context_path,
            decision_log_path=log_path,
            state_dir=tmp_path,
            ledger_path=ledger_path,
        )
    assert json.loads(log_path.read_text(encoding="utf-8")) == []


def test_emergency_text_reply_binds_current_loop_pending_when_ledger_is_empty(tmp_path):
    from scripts.m8_callback_ingress import ingest_text_reply_event

    context = _context("DEC-PV1-010-PRODUCT-001")
    context["source_run"] = "production-v1-20260824-010"
    context["run_id"] = "production-v1-20260824-010"
    context["work_item_id"] = "PV1-010-BOOKSHELF-EVO-014"
    context["target"]["proposal_id"] = "PV1-EVO-014"
    context["proposal"]["proposal_id"] = "PV1-EVO-014"
    context_path = tmp_path / "production-v1-current-pending-decision-context.json"
    _write_json(context_path, context)
    _write_json(tmp_path / "log.json", [])
    _write_json(
        tmp_path / "production-v1-continuous-loop-state.json",
        {
            "state": "WAITING_PRODUCT_DECISION",
            "pending_decision": {
                "decision_id": "DEC-PV1-010-PRODUCT-001",
                "run_id": "production-v1-20260824-010",
                "proposal_id": "PV1-EVO-014",
                "current_pending_context_path": "production-v1-current-pending-decision-context.json",
                "telegram": {"provider": "telegram", "messageId": "608"},
                "telegram_send_state": "sent",
            },
        },
    )

    result = ingest_text_reply_event(
        text="承認",
        reply_to_message_id="608",
        sender_id="8000000001",
        pending_context_path=context_path,
        decision_log_path=tmp_path / "log.json",
        observed_at="2026-09-05T13:52:05Z",
        state_dir=tmp_path,
    )

    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "selected"
    assert result["decision"]["provenance"]["clean_run_eligible"] is False
    assert result["ack"] == "Approved"


def test_unbound_approval_text_is_not_a_product_decision(tmp_path):
    from scripts.m8_callback_ingress import IngressError, ingest_text_reply_event

    with pytest.raises(IngressError, match="reply binding|message"):
        ingest_text_reply_event(
            text="承認",
            reply_to_message_id=None,
            sender_id="8000000001",
            pending_context_path=tmp_path / "pending.json",
            decision_log_path=tmp_path / "log.json",
            state_dir=tmp_path,
        )
