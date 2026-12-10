import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts import m8_telegram_live_trial, production_v1_supervisor
from scripts.human_decision_reissue import reconcile_pending_product_decisions
from scripts.human_decision_transport import decision_fingerprint
from scripts.m8_telegram_live_trial import LiveTrialError, build_m8_button_presentation
from scripts.production_v1_continuous_loop import load_loop_state, save_loop_state
from scripts.production_v1_issue_ready import build_issue_ready_sender
from scripts.production_v1_offpath_recovery import (
    HUMAN_RECOVERY_REQUIRED,
    build_recovery_button_presentation,
    recover_once,
    send_recovery_telegram,
)
from scripts.production_v1_runner import advance_run, create_run, save_state
from scripts.production_v1_telegram_ledger import load_ledger, record_telegram_notification
from tests.test_human_decision_transport_neutrality import (
    IF_CHANNEL,
    TELEGRAM_OPERATOR,
    RecordingRunner,
    _discord_delivery,
    _registry,
    _set_authority,
    _write_json,
    openclaw_discord_send_stdout,
)


LEDGER = "production-v1-telegram-notification-ledger.json"
NOW = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)


def _ledger(state_dir):
    return load_ledger(Path(state_dir) / LEDGER)["notifications"]


def _no_telegram_target(*_args, **_kwargs):
    raise AssertionError("Telegram target must not be resolved under Discord authority")


class AuthoritySender:
    """Returns a reference for whichever transport the test declares authoritative."""

    def __init__(self, *, created=NOW):
        self.calls = []
        self.next_id = 1560000000000000700
        self.created = created

    def reference(self, transport):
        message_id = str(self.next_id)
        self.next_id += 1
        if transport == "discord":
            return _discord_delivery(message_id, created=self.created)
        return {"provider": "telegram", "messageId": message_id, "sender_id": TELEGRAM_OPERATOR}


# --- Telegram target dependency ----------------------------------------------------------


def test_discord_authority_product_sender_needs_no_telegram_target(monkeypatch):
    _set_authority("discord")
    calls = {}
    monkeypatch.setattr(production_v1_supervisor, "resolve_telegram_target", _no_telegram_target)

    def fake_send(context, *, target):
        calls["target"] = target
        return {"provider": "discord", "messageId": "1560000000000000001"}

    monkeypatch.setattr(production_v1_supervisor, "send_continuous_loop_product_decision", fake_send)
    sender = production_v1_supervisor.build_continuous_loop_sender()
    assert sender({"decision_context": {"decision_id": "DEC-1"}})["provider"] == "discord"
    assert calls["target"] is None


def test_telegram_authority_product_sender_still_requires_telegram_target(monkeypatch):
    def missing_target():
        raise LiveTrialError("Telegram target is not configured")

    monkeypatch.setattr(production_v1_supervisor, "resolve_telegram_target", missing_target)
    sender = production_v1_supervisor.build_continuous_loop_sender()
    with pytest.raises(LiveTrialError, match="Telegram target"):
        sender({"decision_context": {"decision_id": "DEC-1"}})


def test_discord_authority_issue_ready_sender_needs_no_telegram_target(tmp_path, monkeypatch):
    _set_authority("discord")
    monkeypatch.setenv("IDEA_FOUNDRY_FLEET_REGISTRY", str(_registry(tmp_path)))
    monkeypatch.setenv("OPENCLAW_CONFIG_PATH", str(tmp_path / "missing-openclaw.json"))
    monkeypatch.setattr(m8_telegram_live_trial, "resolve_telegram_target", _no_telegram_target)
    runner = RecordingRunner(openclaw_discord_send_stdout("1560000000000000300"))
    reference = build_issue_ready_sender(runner=runner)({"text": "Issue Review", "presentation": None})
    assert reference["provider"] == "discord" and reference["channelId"] == IF_CHANNEL
    assert "sender_id" not in reference
    argv = runner.calls[0]
    assert argv[argv.index("--channel") + 1] == "discord"


def test_telegram_authority_issue_ready_sender_resolves_telegram_target(monkeypatch):
    monkeypatch.setattr(m8_telegram_live_trial, "resolve_telegram_target", lambda: TELEGRAM_OPERATOR)
    runner = RecordingRunner(json.dumps({"messageId": 905}))
    reference = build_issue_ready_sender(runner=runner)({"text": "Issue Review", "presentation": None})
    assert reference == {"provider": "telegram", "messageId": "905", "sender_id": TELEGRAM_OPERATOR}
    argv = runner.calls[0]
    assert argv[argv.index("--target") + 1] == TELEGRAM_OPERATOR


def test_telegram_authority_issue_ready_sender_fails_without_telegram_target(monkeypatch):
    def missing_target():
        raise LiveTrialError("Telegram target is not configured")

    monkeypatch.setattr(m8_telegram_live_trial, "resolve_telegram_target", missing_target)
    runner = RecordingRunner("{}")
    with pytest.raises(LiveTrialError):
        build_issue_ready_sender(runner=runner)({"text": "Issue Review", "presentation": None})
    assert runner.calls == []


def test_recovery_send_uses_telegram_target_only_under_telegram_authority(monkeypatch):
    seen = []
    context = {"decision_id": "DEC-OPR-X", "approval_summary": ["Loop stopped"]}
    monkeypatch.setenv("IDEA_FOUNDRY_TELEGRAM_TARGET", TELEGRAM_OPERATOR)
    send_recovery_telegram(context, sender=lambda ctx, *, target, text: seen.append(target) or {"messageId": "1"})
    _set_authority("discord")
    monkeypatch.delenv("IDEA_FOUNDRY_TELEGRAM_TARGET")
    monkeypatch.setattr("scripts.production_v1_offpath_recovery.resolve_telegram_target", _no_telegram_target)
    send_recovery_telegram(context, sender=lambda ctx, *, target, text: seen.append(target) or {"messageId": "2"})
    assert seen == [TELEGRAM_OPERATOR, None]


def test_completion_feedback_sender_uses_telegram_target_only_under_telegram_authority(monkeypatch):
    from scripts import completion_feedback_bridge

    seen = []
    monkeypatch.setattr(
        completion_feedback_bridge, "send_prompt_via_openclaw", lambda text, *, target, presentation: seen.append(target) or {}
    )
    monkeypatch.setattr(completion_feedback_bridge, "resolve_telegram_target", lambda: TELEGRAM_OPERATOR)
    context = {"decision_id": "DEC-CFB-1", "approval_summary": ["Next slice"]}
    completion_feedback_bridge.send_completion_feedback_decision(context)
    _set_authority("discord")
    monkeypatch.setattr(completion_feedback_bridge, "resolve_telegram_target", _no_telegram_target)
    completion_feedback_bridge.send_completion_feedback_decision(context)
    assert seen == [TELEGRAM_OPERATOR, None]


# --- off-path recovery reissue -----------------------------------------------------------


def _recovery_sender(sender, transport_of):
    def _send(context, *, target, text):
        sender.calls.append({"decision_id": context["decision_id"], "target": target, "text": text})
        return sender.reference(transport_of())

    return _send


def _blocked_observations():
    return {
        "observed_at": "2026-09-28T12:00:00Z",
        "conditions": [
            {"code": "continuous_loop_blocked", "classification": HUMAN_RECOVERY_REQUIRED, "detail": {"block_reason": "stuck"}}
        ],
    }


def test_offpath_recovery_decision_is_reissued_on_authority_change(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEA_FOUNDRY_TELEGRAM_TARGET", TELEGRAM_OPERATOR)
    authority = {"transport": "telegram"}
    sender = AuthoritySender()
    send = _recovery_sender(sender, lambda: authority["transport"])
    first = recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    assert first["telegram"]["type"] == "recovery_decision"
    decision_id = first["telegram"]["decision_id"]

    unchanged = recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    assert unchanged["actions"][0]["status"] == "already-sent"
    assert len(sender.calls) == 1

    _set_authority("discord")
    authority["transport"] = "discord"
    switched = recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    action = switched["actions"][0]
    assert action["status"] == "reissued"
    assert sender.calls[-1]["target"] is None
    assert sender.calls[-1]["decision_id"] == decision_id
    notifications = _ledger(tmp_path)
    assert [(item["transport"], item["status"], item["decision_id"]) for item in notifications] == [
        ("telegram", "superseded", decision_id),
        ("discord", "pending", decision_id),
    ]
    assert notifications[0]["terminal_reason"] == "replaced_transport_migration"
    assert not (tmp_path / "m8-telegram-product-decisions-log.json").exists()

    _set_authority("telegram")
    authority["transport"] = "telegram"
    rolled_back = recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    assert rolled_back["actions"][0]["status"] == "reissued"
    assert [(item["transport"], item["status"]) for item in _ledger(tmp_path)] == [
        ("telegram", "superseded"),
        ("discord", "superseded"),
        ("telegram", "pending"),
    ]


def test_offpath_recovery_reissue_skips_recorded_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEA_FOUNDRY_TELEGRAM_TARGET", TELEGRAM_OPERATOR)
    sender = AuthoritySender()
    send = _recovery_sender(sender, lambda: "discord")
    first = recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    _write_json(tmp_path / "m8-telegram-product-decisions-log.json", [{"decision_id": first["telegram"]["decision_id"], "result": "rejected"}])
    _set_authority("discord")
    again = recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    assert again["actions"][0]["status"] == "already-sent"
    assert len(sender.calls) == 1


def test_offpath_recovery_dry_run_never_reissues(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEA_FOUNDRY_TELEGRAM_TARGET", TELEGRAM_OPERATOR)
    sender = AuthoritySender()
    send = _recovery_sender(sender, lambda: "discord")
    recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    _set_authority("discord")
    recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=True, send_telegram=False, telegram_sender=send)
    assert len(sender.calls) == 1


def test_offpath_recovery_discord_card_is_redelivered_before_expiry(tmp_path, monkeypatch):
    _set_authority("discord")
    sender = AuthoritySender()
    expiring = {"value": True}

    def send(context, *, target, text):
        sender.calls.append(context["decision_id"])
        reference = sender.reference("discord")
        if expiring["value"]:
            reference = _discord_delivery(reference["messageId"], created=datetime.now(timezone.utc) - timedelta(minutes=25), ttl_ms=1_800_000)
            reference["fingerprint"] = decision_fingerprint(build_recovery_button_presentation(context))
        return reference

    recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    expiring["value"] = False
    again = recover_once(_blocked_observations(), state_dir=tmp_path, dry_run=False, send_telegram=True, telegram_sender=send)
    assert again["actions"][0]["status"] == "redelivered"
    assert [(item["status"], item["delivery"]["state"]) for item in _ledger(tmp_path)] == [
        ("superseded", "superseded"),
        ("pending", "active"),
    ]


# --- completion-feedback Product Decision reissue --------------------------------------


def _completion_feedback_fixture(tmp_path, *, state="WAITING_PRODUCT_DECISION"):
    run = advance_run(
        create_run(
            run_id="cfb-mapalbum-i12",
            run_type="existing-project",
            work_item_id="CFB-MAPALBUM-012",
            repository="kyamada1928/mapalbum",
            product_id="mapalbum",
            proposal_id="CFB-MAPALBUM-012-P",
        )
    )
    assert run["state"] == "WAITING_PRODUCT_DECISION"
    context = {
        "decision_id": "DEC-CFB-MAPALBUM-I12",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "approval_summary": ["MapAlbum", "Next slice: offline tiles"],
        "target": {"track": "existing-product", "product_id": "mapalbum", "proposal_id": run["proposal_id"], "repository": run["repository"]},
    }
    run["pending_decision_context"] = context
    run["state"] = state
    save_state(run, tmp_path / "production-v1-run-completion-mapalbum-issue-12-state.json")
    context_path = _write_json(tmp_path / "completion-feedback-mapalbum-issue-12-pending-decision-context.json", context)
    record_telegram_notification(
        tmp_path / LEDGER,
        gate="product",
        run_id=run["run_id"],
        decision_id=context["decision_id"],
        repository=run["repository"],
        telegram={"message_id": "880"},
        pending_context_path=str(context_path),
        delivery_reference={"provider": "telegram", "messageId": "880"},
    )
    return run, context


def _card_sender(sender, transport):
    def _send(text, presentation):
        sender.calls.append({"text": text, "presentation": presentation})
        return sender.reference(transport)

    return _send


def test_completion_feedback_decision_is_reissued_on_authority_change(tmp_path):
    run, context = _completion_feedback_fixture(tmp_path)
    sender = AuthoritySender()
    assert reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "telegram"), now=NOW) == []
    _set_authority("discord")
    results = reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "discord"), now=NOW)
    assert [(item["result"], item["reason"], item["decision_id"]) for item in results] == [
        ("reissued", "transport-migration", context["decision_id"])
    ]
    assert sender.calls[0]["presentation"] == build_m8_button_presentation(context)
    assert "Next slice: offline tiles" in sender.calls[0]["text"]
    assert [(item["transport"], item["status"]) for item in _ledger(tmp_path)] == [("telegram", "superseded"), ("discord", "pending")]
    assert reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "discord"), now=NOW) == []
    _set_authority("telegram")
    results = reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "telegram"), now=NOW)
    assert results[0]["result"] == "reissued"
    assert [(item["transport"], item["status"]) for item in _ledger(tmp_path)] == [
        ("telegram", "superseded"),
        ("discord", "superseded"),
        ("telegram", "pending"),
    ]
    assert len(sender.calls) == 2


@pytest.mark.parametrize("state", ["ISSUE_DRAFT_READY", "BLOCKED", "COMPLETE"])
def test_completion_feedback_decision_no_longer_waiting_is_not_reissued(tmp_path, state):
    _completion_feedback_fixture(tmp_path, state=state)
    _set_authority("discord")
    sender = AuthoritySender()
    assert reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "discord"), now=NOW) == []
    assert sender.calls == []


def test_recorded_or_loop_owned_product_decision_is_not_reissued(tmp_path):
    run, context = _completion_feedback_fixture(tmp_path)
    _set_authority("discord")
    sender = AuthoritySender()
    loop_state = load_loop_state(tmp_path)
    loop_state["pending_decision"] = {"decision_id": context["decision_id"], "run_id": run["run_id"]}
    save_loop_state(tmp_path, loop_state)
    assert reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "discord"), now=NOW) == []
    loop_state["pending_decision"] = None
    save_loop_state(tmp_path, loop_state)
    _write_json(tmp_path / "m8-telegram-product-decisions-log.json", [{"decision_id": context["decision_id"], "result": "deferred"}])
    assert reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "discord"), now=NOW) == []
    assert sender.calls == []


def test_invalid_authority_blocks_product_reissue(tmp_path):
    _completion_feedback_fixture(tmp_path)
    _set_authority(None, document="{broken")
    sender = AuthoritySender()
    results = reconcile_pending_product_decisions(tmp_path, send=_card_sender(sender, "discord"), now=NOW)
    assert results[0]["result"] == "blocked"
    assert sender.calls == []


def test_failed_product_reissue_keeps_old_card_and_reports(tmp_path):
    _completion_feedback_fixture(tmp_path)
    _set_authority("discord")

    def failing(_text, _presentation):
        raise LiveTrialError("Discord decision send failed")

    results = reconcile_pending_product_decisions(tmp_path, send=failing, now=NOW)
    assert results[0]["result"] == "failed"
    assert [(item["transport"], item["status"]) for item in _ledger(tmp_path)] == [("telegram", "pending")]


def test_supervisor_tick_runs_product_reissue(tmp_path, monkeypatch, capsys):
    _completion_feedback_fixture(tmp_path)
    _set_authority("discord")
    sender = AuthoritySender()
    monkeypatch.setattr(production_v1_supervisor, "send_ledger_decision_card", _card_sender(sender, "discord"))
    production_v1_supervisor._maintain_decision_delivery(tmp_path, None)
    assert "Pending Product Decision reissue" in capsys.readouterr().out
    assert [(item["transport"], item["status"]) for item in _ledger(tmp_path)] == [("telegram", "superseded"), ("discord", "pending")]
