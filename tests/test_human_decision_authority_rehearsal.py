"""Isolated telegram → discord → telegram authority switch rehearsal (temporary state root only)."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts import production_v1_supervisor
from scripts.m8_callback_ingress import IngressError, ingest_callback_event
from scripts.production_v1_continuous_loop import load_loop_state, save_loop_state
from scripts.production_v1_issue_ready import maybe_send_issue_ready_prompt
from scripts.production_v1_offpath_recovery import recover_once
from scripts.production_v1_runner import advance_run, create_run
from scripts.production_v1_telegram_ledger import load_ledger, record_telegram_notification
from tests.test_human_decision_reissue import AuthoritySender, _blocked_observations, _completion_feedback_fixture
from tests.test_human_decision_transport_neutrality import (
    TELEGRAM_OPERATOR,
    _discord_actor,
    _discord_ref,
    _issue_ready_fixture,
    _set_authority,
    _telegram_actor,
    _telegram_ref,
    _write_json,
)


LEDGER = "production-v1-telegram-notification-ledger.json"
PRODUCT_LOG = "m8-telegram-product-decisions-log.json"
ISSUE_LOG = "production-v1-issue-ready-decisions-log.json"
LOOP_DECISION = "DEC-PV1-002-PRODUCT-001"
DEFERRED_DECISION = "DEC-PV1-000-PRODUCT-009"


def _pending_by_decision(state_dir):
    pending = {}
    for item in load_ledger(Path(state_dir) / LEDGER)["notifications"]:
        if item.get("status") == "pending":
            pending.setdefault(item["decision_id"], []).append(item)
    return pending


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class Rehearsal:
    def __init__(self, tmp_path, monkeypatch):
        self.dir = tmp_path
        self.transport = "telegram"
        # Ticks run on the real clock, so cards must be fresh relative to it.
        self.sender = AuthoritySender(created=datetime.now(timezone.utc))
        monkeypatch.setenv("IDEA_FOUNDRY_TELEGRAM_TARGET", TELEGRAM_OPERATOR)
        monkeypatch.setattr(production_v1_supervisor, "send_ledger_decision_card", self.card_sender)

    def reference(self):
        return self.sender.reference(self.transport)

    def loop_sender(self, prompt):
        self.sender.calls.append(("loop", prompt["decision_context"]["decision_id"]))
        return self.reference()

    def card_sender(self, text, presentation):
        self.sender.calls.append(("card", presentation["blocks"][0]["buttons"][0]["value"]))
        return self.reference()

    def recovery_sender(self, context, *, target, text):
        self.sender.calls.append(("recovery", context["decision_id"], target))
        return self.reference()

    def issue_sender(self, prompt):
        self.sender.calls.append(("issue", prompt["run_id"]))
        return self.reference()

    def switch(self, transport):
        _set_authority(transport)
        self.transport = transport

    def tick(self, issue_run):
        production_v1_supervisor._maintain_decision_delivery(self.dir, self.loop_sender)
        issue = maybe_send_issue_ready_prompt(issue_run, root=self.dir, state_dir=self.dir, sender=self.issue_sender)
        recovery = recover_once(
            _blocked_observations(), state_dir=self.dir, dry_run=False, send_telegram=True, telegram_sender=self.recovery_sender
        )
        return issue, recovery


def _seed_loop_product(state_dir, reference):
    run = advance_run(
        create_run(
            run_id="production-v1-20260928-002",
            run_type="existing-project",
            work_item_id="PV1-002-BOOKSHELF-EVO-022",
            repository="kyamada1928/BookShelf",
            product_id="bookshelf",
            proposal_id="PV1-EVO-022",
        )
    )
    context = {
        "decision_id": LOOP_DECISION,
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "proposal": {"proposal_id": run["proposal_id"], "title": "Shelf export"},
        "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": run["proposal_id"], "repository": run["repository"]},
        "observed_at": "2026-09-28T00:00:00Z",
    }
    context_rel = "production-v1-run-002-pending-decision-context.json"
    prompt_rel = "production-v1-run-002-product-decision-prompt.json"
    _write_json(state_dir / context_rel, context)
    _write_json(state_dir / prompt_rel, {"decision_context": context, "text": "Shelf export"})
    record_telegram_notification(
        state_dir / LEDGER,
        gate="product",
        run_id=run["run_id"],
        decision_id=LOOP_DECISION,
        telegram={"message_id": reference["messageId"], "allowed_sender_id": TELEGRAM_OPERATOR},
        pending_context_path=str(state_dir / context_rel),
        delivery_reference=reference,
    )
    loop_state = load_loop_state(state_dir)
    loop_state["state"] = "WAITING_PRODUCT_DECISION"
    loop_state["pending_decision"] = {
        "decision_id": LOOP_DECISION,
        "run_id": run["run_id"],
        "proposal_id": run["proposal_id"],
        "work_item_id": run["work_item_id"],
        "repository": run["repository"],
        "pending_context_path": context_rel,
        "prompt_path": prompt_rel,
        "telegram_send_state": "sent",
        "telegram": reference,
    }
    save_loop_state(state_dir, loop_state)
    return context_rel


def _seed_deferred(state_dir):
    """A decision the human already deferred on Telegram; it must never be reissued."""
    run_id = "production-v1-20260901-000"
    context = {
        "decision_id": DEFERRED_DECISION,
        "decision_type": "existing_product_improvement_selection",
        "run_id": run_id,
        "source_run": run_id,
        "work_item_id": "PV1-000-BOOKSHELF-EVO-009",
        "proposal": {"proposal_id": "PV1-EVO-009", "title": "Deferred idea"},
        "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": "PV1-EVO-009", "repository": "kyamada1928/BookShelf"},
        "observed_at": "2026-09-01T00:00:00Z",
    }
    context_path = _write_json(state_dir / "production-v1-run-000-pending-decision-context.json", context)
    record_telegram_notification(
        state_dir / LEDGER,
        gate="product",
        run_id=run_id,
        decision_id=DEFERRED_DECISION,
        telegram={"message_id": "700", "allowed_sender_id": TELEGRAM_OPERATOR},
        pending_context_path=str(context_path),
        delivery_reference={"provider": "telegram", "messageId": "700"},
    )
    result = ingest_callback_event(
        f"m8:v1:defer:{DEFERRED_DECISION}",
        pending_context_path=context_path,
        decision_log_path=state_dir / PRODUCT_LOG,
        message_reference=_telegram_ref("700"),
        human_actor=_telegram_actor(),
        observed_at="2026-09-01T01:00:00Z",
        state_dir=state_dir,
        transport="telegram",
    )
    assert result["ack"] == "Deferred"


def _click_product(state_dir, context_rel, *, transport, message_id):
    reference = _discord_ref(message_id) if transport == "discord" else _telegram_ref(message_id)
    actor = _discord_actor() if transport == "discord" else _telegram_actor()
    return ingest_callback_event(
        f"m8:v1:approve:{LOOP_DECISION}",
        pending_context_path=state_dir / context_rel,
        decision_log_path=state_dir / PRODUCT_LOG,
        message_reference=reference,
        human_actor=actor,
        observed_at="2026-09-28T03:00:00Z",
        state_dir=state_dir,
        transport=transport,
    )


def _assert_one_card_each_on(state_dir, transport, decisions):
    pending = _pending_by_decision(state_dir)
    for decision_id in decisions:
        cards = pending.get(decision_id) or []
        assert len(cards) == 1, (decision_id, cards)
        assert (cards[0].get("transport") or "telegram") == transport, decision_id
    assert DEFERRED_DECISION not in pending


def test_telegram_to_discord_to_telegram_rehearsal(tmp_path, monkeypatch):
    rehearsal = Rehearsal(tmp_path, monkeypatch)
    issue_run, issue_sent, _ = _issue_ready_fixture(tmp_path, transport="telegram")
    issue_decision = f"DEC-PV1-ISSUE-READY-{issue_run['run_id']}"
    loop_context = _seed_loop_product(tmp_path, rehearsal.reference())
    cfb_run, cfb_context = _completion_feedback_fixture(tmp_path)
    _seed_deferred(tmp_path)
    first_recovery = recover_once(
        _blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=rehearsal.recovery_sender
    )
    recovery_decision = first_recovery["telegram"]["decision_id"]
    decisions = [LOOP_DECISION, issue_decision, cfb_context["decision_id"], recovery_decision]
    old_loop_message = load_loop_state(tmp_path)["pending_decision"]["telegram"]["messageId"]
    product_log = _read(tmp_path / PRODUCT_LOG)
    issue_log = _read(tmp_path / ISSUE_LOG)
    _assert_one_card_each_on(tmp_path, "telegram", decisions)

    # Nothing moves while Telegram stays authoritative.
    calls = len(rehearsal.sender.calls)
    issue, _ = rehearsal.tick(issue_sent["run"])
    assert issue["send_status"] == "already_sent"
    assert len(rehearsal.sender.calls) == calls

    # telegram -> discord
    rehearsal.switch("discord")
    issue, recovery = rehearsal.tick(issue_sent["run"])
    assert issue["send_status"] == "replaced"
    assert recovery["actions"][0]["status"] == "reissued"
    _assert_one_card_each_on(tmp_path, "discord", decisions)
    assert _read(tmp_path / PRODUCT_LOG) == product_log
    assert _read(tmp_path / ISSUE_LOG) == issue_log
    assert load_loop_state(tmp_path)["pending_decision"]["decision_id"] == LOOP_DECISION

    # A second tick is a no-op (idempotent), and restart sees the same durable state.
    calls = len(rehearsal.sender.calls)
    issue_run_after = issue["run"]
    issue_again, recovery_again = rehearsal.tick(issue_run_after)
    assert issue_again["send_status"] == "already_sent"
    assert recovery_again["actions"][0]["status"] == "already-sent"
    assert len(rehearsal.sender.calls) == calls

    # The old Telegram card is non-authoritative; the new Discord card is actionable.
    with pytest.raises(IngressError) as excinfo:
        _click_product(tmp_path, loop_context, transport="telegram", message_id=old_loop_message)
    assert excinfo.value.reason_code == "not-authoritative"
    assert _read(tmp_path / PRODUCT_LOG) == product_log

    # discord -> telegram rollback
    discord_loop_message = load_loop_state(tmp_path)["pending_decision"]["telegram"]["messageId"]
    rehearsal.switch("telegram")
    issue, recovery = rehearsal.tick(issue_run_after)
    assert issue["send_status"] == "replaced"
    assert recovery["actions"][0]["status"] == "reissued"
    _assert_one_card_each_on(tmp_path, "telegram", decisions)
    assert _read(tmp_path / PRODUCT_LOG) == product_log
    assert _read(tmp_path / ISSUE_LOG) == issue_log

    with pytest.raises(IngressError) as excinfo:
        _click_product(tmp_path, loop_context, transport="discord", message_id=discord_loop_message)
    assert excinfo.value.reason_code == "not-authoritative"
    with pytest.raises(IngressError) as excinfo:
        _click_product(tmp_path, loop_context, transport="telegram", message_id=old_loop_message)
    assert excinfo.value.reason_code in {"message-mismatch", "notification-superseded"}
    assert _read(tmp_path / PRODUCT_LOG) == product_log

    # Only the current card consumes, exactly once.
    current = load_loop_state(tmp_path)["pending_decision"]["telegram"]["messageId"]
    accepted = _click_product(tmp_path, loop_context, transport="telegram", message_id=current)
    assert accepted["append_status"] == "appended"
    log = _read(tmp_path / PRODUCT_LOG)
    assert [item["decision_id"] for item in log].count(LOOP_DECISION) == 1
    assert [item for item in log if item["decision_id"] == DEFERRED_DECISION][0]["result"] == "deferred"
