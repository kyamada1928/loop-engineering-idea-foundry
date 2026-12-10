import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts.human_decision_transport import (
    DEFAULT_DISCORD_COMPONENT_TTL_MS,
    MAX_DISCORD_COMPONENT_TTL_MS,
    HumanDecisionTransportError,
    decision_fingerprint,
    discord_redelivery_reason,
    parse_discord_send_response,
    resolve_discord_component_ttl_ms,
)
from scripts.m8_callback_ingress import IngressError
from scripts.m8_telegram_live_trial import build_m8_button_presentation
from scripts.production_v1_continuous_loop import (
    load_loop_state,
    maintain_pending_decision_delivery,
    save_loop_state,
)
from scripts.production_v1_issue_ready import maybe_send_issue_ready_prompt
from scripts.production_v1_runner import advance_run
from scripts.production_v1_telegram_ledger import load_ledger, record_telegram_notification
from tests.test_human_decision_transport_neutrality import (
    IF_CHANNEL,
    FakeSender,
    _discord_actor,
    _discord_delivery,
    _discord_ref,
    _ingest_issue,
    _ingest_product,
    _issue_ready_fixture,
    _log,
    _product_context,
    _run,
    _set_authority,
    _telegram_actor,
    _telegram_ref,
    _write_json,
    openclaw_discord_send_stdout,
)


LEDGER = "production-v1-telegram-notification-ledger.json"
NOW = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)
FIRST_MESSAGE = "1560000000000000001"


def _ledger(tmp_path):
    return load_ledger(tmp_path / LEDGER)["notifications"]


# --- send reply parsing / TTL ----------------------------------------------------------


def test_live_message_send_reply_is_parsed_from_canonical_fields():
    sent = parse_discord_send_response(openclaw_discord_send_stdout("1000000000000000012"), channel_id=IF_CHANNEL)
    assert sent == {"messageId": "1000000000000000012", "channelId": IF_CHANNEL, "sentAtMs": 1790522728664}


def _mutated_reply(mutate):
    payload = json.loads(openclaw_discord_send_stdout("1000000000000000012"))
    mutate(payload)
    return json.dumps(payload)


@pytest.mark.parametrize(
    "raw, reason",
    [
        ("not json", "discord-send-response-invalid"),
        (_mutated_reply(lambda p: p.update(dryRun=True)), "discord-send-response-invalid"),
        (_mutated_reply(lambda p: p["payload"].update(deliveryStatus="failed")), "discord-send-response-invalid"),
        (_mutated_reply(lambda p: p.update(channel="telegram")), "discord-send-response-invalid"),
        (_mutated_reply(lambda p: p.update(messageId="1000000000000000013")), "discord-send-unbound"),
        (_mutated_reply(lambda p: p.update(messageId="not-a-snowflake")), "discord-send-unbound"),
        (_mutated_reply(lambda p: p.pop("messageId")), "discord-send-unbound"),
        (
            _mutated_reply(lambda p: p["payload"]["result"]["receipt"]["parts"][0]["raw"].update(channelId="1000000000000000008")),
            "discord-send-channel-mismatch",
        ),
        (_mutated_reply(lambda p: p["payload"]["result"]["receipt"].pop("sentAt")), "discord-send-response-invalid"),
    ],
)
def test_untrusted_message_send_reply_is_rejected(raw, reason):
    with pytest.raises(HumanDecisionTransportError) as excinfo:
        parse_discord_send_response(raw, channel_id=IF_CHANNEL)
    assert excinfo.value.reason_code == reason


@pytest.mark.parametrize(
    "config, expected",
    [
        ({}, DEFAULT_DISCORD_COMPONENT_TTL_MS),
        ({"channels": {"discord": {"agentComponents": {"ttlMs": 86_400_000}}}}, 86_400_000),
        ({"channels": {"discord": {"agentComponents": {"ttlMs": 90_000_000}}}}, MAX_DISCORD_COMPONENT_TTL_MS),
        ({"channels": {"discord": {"agentComponents": {"ttlMs": 0}}}}, DEFAULT_DISCORD_COMPONENT_TTL_MS),
        ({"channels": {"discord": {"agentComponents": {"ttlMs": True}}}}, DEFAULT_DISCORD_COMPONENT_TTL_MS),
    ],
)
def test_component_ttl_follows_openclaw_config(config, expected):
    assert resolve_discord_component_ttl_ms(config=config) == expected


def test_component_ttl_reads_openclaw_config_path(tmp_path):
    path = _write_json(tmp_path / "openclaw.json", {"channels": {"discord": {"agentComponents": {"ttlMs": 86_400_000}}}})
    assert resolve_discord_component_ttl_ms(env={"OPENCLAW_CONFIG_PATH": str(path)}) == 86_400_000
    assert resolve_discord_component_ttl_ms(env={"OPENCLAW_CONFIG_PATH": str(tmp_path / "none.json")}) == 1_800_000


@pytest.mark.parametrize(
    "offset_minutes, reason",
    [(60, None), (10, "component-expiring"), (5, "component-expiring"), (0, "component-expired"), (-1, "component-expired")],
)
def test_redelivery_reason_uses_ten_minute_margin(offset_minutes, reason):
    reference = {"provider": "discord", "expiresAt": (NOW + timedelta(minutes=offset_minutes)).isoformat()}
    assert discord_redelivery_reason(reference, now=NOW) == reason


def test_redelivery_reason_ignores_telegram_and_flags_unknown_expiry():
    assert discord_redelivery_reason({"provider": "telegram", "messageId": "701"}, now=NOW) is None
    assert discord_redelivery_reason({"provider": "discord", "messageId": FIRST_MESSAGE}, now=NOW) == "no-expiry-recorded"


# --- Product Decision lifecycle --------------------------------------------------------


def _product_loop_fixture(tmp_path, *, created=NOW - timedelta(minutes=25), ttl_ms=1_800_000, paused=False):
    """A pending Product Decision whose active Discord card was delivered at ``created``."""
    _set_authority("discord")
    run = advance_run(_run())
    context = _product_context(run)
    context_path = _write_json(tmp_path / "production-v1-current-pending-decision-context.json", context)
    log_path = _write_json(tmp_path / "m8-telegram-product-decisions-log.json", [])
    prompt_rel = "production-v1-run-001-product-decision-prompt.json"
    _write_json(tmp_path / prompt_rel, {"decision_context": context, "text": "product decision"})
    delivered = {**_discord_delivery(FIRST_MESSAGE, created=created, ttl_ms=ttl_ms)}
    delivered["fingerprint"] = decision_fingerprint(build_m8_button_presentation(context))
    record_telegram_notification(
        tmp_path / LEDGER,
        gate="product",
        run_id=run["run_id"],
        decision_id=context["decision_id"],
        pending_context_path=str(context_path),
        delivery_reference=delivered,
    )
    loop_state = load_loop_state(tmp_path)
    loop_state["state"] = "WAITING_PRODUCT_DECISION"
    loop_state["pending_decision"] = {
        "decision_id": context["decision_id"],
        "run_id": run["run_id"],
        "proposal_id": run["proposal_id"],
        "work_item_id": run["work_item_id"],
        "repository": run["repository"],
        "pending_context_path": context_path.name,
        "current_pending_context_path": context_path.name,
        "prompt_path": prompt_rel,
        "telegram_send_state": "sent",
        "telegram": delivered,
    }
    if paused:
        loop_state["state"] = "PAUSE_REQUESTED"
        loop_state["operator_pause"] = {"requested": True, "reason": "maintenance", "paused_by": {"kind": "operator"}}
    save_loop_state(tmp_path, loop_state)
    return run, context, context_path, log_path


class DiscordSender(FakeSender):
    def __init__(self, *, created=NOW, fail=False):
        super().__init__("discord")
        self.created = created
        self.fail = fail

    def send(self, prompt):
        if self.fail:
            raise RuntimeError("discord-send-failed")
        message_id = str(self.next_id)
        self.next_id += 1
        self.sent.append(prompt)
        return _discord_delivery(message_id, created=self.created)


def test_product_card_is_redelivered_before_component_expiry(tmp_path):
    run, context, context_path, log_path = _product_loop_fixture(tmp_path)
    sender = DiscordSender()
    result = maintain_pending_decision_delivery(tmp_path, sender=sender.send, now=NOW)
    assert result["result"] == "redelivered" and result["reason"] == "component-expiring"
    assert sender.sent[0]["decision_context"]["decision_id"] == context["decision_id"]
    notifications = _ledger(tmp_path)
    assert [(item["status"], item["delivery"]["state"], item["delivery"]["attempt"]) for item in notifications] == [
        ("superseded", "superseded", 1),
        ("pending", "active", 2),
    ]
    assert {item["decision_id"] for item in notifications} == {context["decision_id"]}
    assert notifications[0]["terminal_reason"] == "replaced_component_expiry"
    assert notifications[1]["delivery"]["prompt_path"].endswith("product-decision-prompt.json")
    assert load_loop_state(tmp_path)["pending_decision"]["telegram"]["messageId"] == result["message_id"]
    assert _log(log_path) == []


def test_product_card_past_expiry_is_marked_expired_and_redelivered(tmp_path):
    _product_loop_fixture(tmp_path, created=NOW - timedelta(minutes=45))
    result = maintain_pending_decision_delivery(tmp_path, sender=DiscordSender().send, now=NOW)
    assert result["reason"] == "component-expired"
    assert _ledger(tmp_path)[0]["delivery"]["state"] == "expired"


def test_old_product_card_is_stale_after_redelivery_and_new_card_consumes(tmp_path):
    run, context, context_path, log_path = _product_loop_fixture(tmp_path)
    # Ingest checks expiry on the real clock, so the redelivered card must be fresh relative to it.
    sender = DiscordSender(created=datetime.now(timezone.utc))
    result = maintain_pending_decision_delivery(tmp_path, sender=sender.send, now=NOW)
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(
            tmp_path, context, context_path, log_path, transport="discord", reference=_discord_ref(FIRST_MESSAGE), actor=_discord_actor()
        )
    assert excinfo.value.reason_code == "stale-delivery"
    assert "Decision not consumed" in excinfo.value.ack
    assert _log(log_path) == []
    accepted = _ingest_product(
        tmp_path,
        context,
        context_path,
        log_path,
        transport="discord",
        reference=_discord_ref(result["message_id"]),
        actor=_discord_actor(),
    )
    assert accepted["append_status"] == "appended"
    assert len(_log(log_path)) == 1


def test_expired_active_product_card_is_stale_before_reconcile(tmp_path):
    run, context, context_path, log_path = _product_loop_fixture(tmp_path, created=datetime.now(timezone.utc) - timedelta(hours=1))
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(
            tmp_path, context, context_path, log_path, transport="discord", reference=_discord_ref(FIRST_MESSAGE), actor=_discord_actor()
        )
    assert excinfo.value.reason_code == "stale-delivery"
    assert _log(log_path) == []


def test_product_reconcile_is_idempotent_and_restart_safe(tmp_path):
    _product_loop_fixture(tmp_path)
    sender = DiscordSender()
    assert maintain_pending_decision_delivery(tmp_path, sender=sender.send, now=NOW)["result"] == "redelivered"
    # A fresh process sees only durable state.
    for _ in range(3):
        assert maintain_pending_decision_delivery(tmp_path, sender=DiscordSender().send, now=NOW)["result"] == "active"
    assert len(sender.sent) == 1
    assert [item["status"] for item in _ledger(tmp_path)] == ["superseded", "pending"]


def test_orphaned_product_delivery_is_abandoned_on_next_reconcile(tmp_path):
    run, context, context_path, _ = _product_loop_fixture(tmp_path, created=NOW)
    # Crash between ledger record and loop-state update left a second pending card.
    record_telegram_notification(
        tmp_path / LEDGER,
        gate="product",
        run_id=run["run_id"],
        decision_id=context["decision_id"],
        pending_context_path=str(context_path),
        delivery_reference=_discord_delivery("1560000000000000555", created=NOW),
    )
    assert maintain_pending_decision_delivery(tmp_path, sender=DiscordSender().send, now=NOW)["result"] == "active"
    states = [(item["delivery"]["message_id"], item["status"], item["delivery"]["state"]) for item in _ledger(tmp_path)]
    assert states == [(FIRST_MESSAGE, "pending", "active"), ("1560000000000000555", "superseded", "abandoned")]


def test_failed_product_redelivery_keeps_current_card(tmp_path):
    _product_loop_fixture(tmp_path)
    result = maintain_pending_decision_delivery(tmp_path, sender=DiscordSender(fail=True).send, now=NOW)
    assert result["result"] == "failed"
    pending = load_loop_state(tmp_path)["pending_decision"]
    assert pending["telegram"]["messageId"] == FIRST_MESSAGE and pending["telegram_send_state"] == "sent"
    assert pending["redelivery_error"] == "discord-send-failed"
    assert [item["status"] for item in _ledger(tmp_path)] == ["pending"]


@pytest.mark.parametrize("result", ["deferred", "selected", "rejected"])
def test_recorded_product_decision_is_never_redelivered(tmp_path, result):
    run, context, _, log_path = _product_loop_fixture(tmp_path)
    _write_json(log_path, [{"decision_id": context["decision_id"], "source_run": run["run_id"], "result": result}])
    sender = DiscordSender()
    assert maintain_pending_decision_delivery(tmp_path, sender=sender.send, now=NOW)["result"] == "decision-recorded"
    assert sender.sent == []


def test_product_maintenance_runs_while_paused_without_generating_runs(tmp_path):
    _product_loop_fixture(tmp_path, paused=True)
    before = sorted(path.name for path in tmp_path.iterdir())
    result = maintain_pending_decision_delivery(tmp_path, sender=DiscordSender().send, now=NOW)
    assert result["result"] == "redelivered"
    loop_state = load_loop_state(tmp_path)
    assert loop_state["state"] == "PAUSE_REQUESTED"
    assert loop_state["operator_pause"]["requested"] is True
    assert loop_state["candidate_attempts"] == 0
    after = sorted(path.name for path in tmp_path.iterdir())
    assert after == before


def test_product_redelivery_blocks_on_fingerprint_mismatch(tmp_path):
    _product_loop_fixture(tmp_path)
    loop_state = load_loop_state(tmp_path)
    loop_state["pending_decision"]["telegram"]["fingerprint"] = "sha256:" + "0" * 64
    save_loop_state(tmp_path, loop_state)
    sender = DiscordSender()
    result = maintain_pending_decision_delivery(tmp_path, sender=sender.send, now=NOW)
    assert result == {"result": "blocked", "reason": "fingerprint-mismatch"}
    assert sender.sent == []


def test_authority_change_reissues_product_card_while_paused(tmp_path):
    run, context, context_path, log_path = _product_loop_fixture(tmp_path, paused=True)
    _set_authority("telegram")
    telegram = FakeSender("telegram")
    result = maintain_pending_decision_delivery(tmp_path, sender=telegram.send, now=NOW)
    assert result == {"result": "reissued", "reason": "transport-migration", "transport": "telegram"}
    assert [(item["transport"], item["status"]) for item in _ledger(tmp_path)] == [("discord", "superseded"), ("telegram", "pending")]
    assert load_loop_state(tmp_path)["state"] == "PAUSE_REQUESTED"
    _set_authority("discord")
    discord = DiscordSender()
    result = maintain_pending_decision_delivery(tmp_path, sender=discord.send, now=NOW)
    assert result["result"] == "reissued"
    assert [(item["transport"], item["status"]) for item in _ledger(tmp_path)] == [
        ("discord", "superseded"),
        ("telegram", "superseded"),
        ("discord", "pending"),
    ]
    assert {item["decision_id"] for item in _ledger(tmp_path)} == {context["decision_id"]}
    assert _log(log_path) == []


def test_undelivered_product_decision_is_left_to_the_loop(tmp_path):
    _product_loop_fixture(tmp_path)
    loop_state = load_loop_state(tmp_path)
    loop_state["pending_decision"]["telegram_send_state"] = "not_attempted"
    save_loop_state(tmp_path, loop_state)
    sender = DiscordSender()
    assert maintain_pending_decision_delivery(tmp_path, sender=sender.send, now=NOW)["result"] == "not-delivered"
    assert sender.sent == []


def test_invalid_authority_blocks_product_maintenance(tmp_path):
    _product_loop_fixture(tmp_path)
    _set_authority(None, document="{broken")
    sender = DiscordSender()
    result = maintain_pending_decision_delivery(tmp_path, sender=sender.send, now=NOW)
    assert result["result"] == "blocked"
    assert sender.sent == []


# --- Issue Ready lifecycle -------------------------------------------------------------


class ExpiringIssueSender(FakeSender):
    """Discord sender whose cards were registered ``age`` ago with the default 30 minute TTL."""

    def __init__(self, age):
        super().__init__("discord")
        self.age = age
        self.next_id = 1560000000000000900

    def send(self, prompt):
        message_id = str(self.next_id)
        self.next_id += 1
        self.sent.append(prompt)
        return _discord_delivery(message_id, created=datetime.now(timezone.utc) - self.age, ttl_ms=1_800_000)


def _issue_ready_discord(tmp_path, monkeypatch, *, age=timedelta(minutes=25)):
    _set_authority("discord")
    monkeypatch.setattr("tests.test_human_decision_transport_neutrality.FakeSender", lambda transport: ExpiringIssueSender(age))
    return _issue_ready_fixture(tmp_path, transport="discord")


def test_issue_ready_card_is_redelivered_before_component_expiry(tmp_path, monkeypatch):
    run, sent, _ = _issue_ready_discord(tmp_path, monkeypatch)
    old_message = sent["telegram"]["messageId"]
    sender = FakeSender("discord")
    redelivered = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send)
    assert redelivered["send_status"] == "redelivered"
    assert redelivered["run"]["issue_ready_gate"]["redelivery_reason"] == "component-expiring"
    assert "buttons expired" in sender.sent[0]["text"]
    new_message = redelivered["telegram"]["messageId"]
    context = json.loads((tmp_path / "production-v1-current-pending-issue-ready-context.json").read_text())
    assert context["accepted_message_ids"] == [new_message]
    issue = [item for item in _ledger(tmp_path) if item["gate"] == "issue_ready"]
    assert [(item["status"], item["delivery"]["state"], item["delivery"]["attempt"]) for item in issue] == [
        ("superseded", "superseded", 1),
        ("pending", "active", 2),
    ]
    with pytest.raises(IngressError) as excinfo:
        _ingest_issue(tmp_path, run, "ready", transport="discord", reference=_discord_ref(old_message), actor=_discord_actor())
    assert excinfo.value.reason_code == "stale-delivery"
    assert _log(tmp_path / "production-v1-issue-ready-decisions-log.json") == []
    result = _ingest_issue(tmp_path, run, "ready", transport="discord", reference=_discord_ref(new_message), actor=_discord_actor())
    assert result["ack"] == "Ready approved"


def test_issue_ready_redelivery_is_idempotent(tmp_path, monkeypatch):
    _, sent, _ = _issue_ready_discord(tmp_path, monkeypatch)
    sender = FakeSender("discord")
    redelivered = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send)
    again = maybe_send_issue_ready_prompt(redelivered["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send)
    assert again["send_status"] == "already_sent"
    assert len(sender.sent) == 1


def test_expired_issue_ready_card_is_stale_and_marked_expired(tmp_path, monkeypatch):
    run, sent, _ = _issue_ready_discord(tmp_path, monkeypatch, age=timedelta(minutes=45))
    old_message = sent["telegram"]["messageId"]
    with pytest.raises(IngressError) as excinfo:
        _ingest_issue(tmp_path, run, "ready", transport="discord", reference=_discord_ref(old_message), actor=_discord_actor())
    assert excinfo.value.reason_code == "stale-delivery"
    redelivered = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=FakeSender("discord").send)
    assert redelivered["run"]["issue_ready_gate"]["redelivery_reason"] == "component-expired"
    assert [item["delivery"]["state"] for item in _ledger(tmp_path) if item["gate"] == "issue_ready"] == ["expired", "active"]


def test_failed_issue_ready_redelivery_keeps_current_binding(tmp_path, monkeypatch):
    run, sent, _ = _issue_ready_discord(tmp_path, monkeypatch)
    old_message = sent["telegram"]["messageId"]
    sender = DiscordSender(fail=True)
    with pytest.raises(Exception):
        maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send)
    context = json.loads((tmp_path / "production-v1-current-pending-issue-ready-context.json").read_text())
    assert context["accepted_message_ids"] == [old_message]
    assert [item["status"] for item in _ledger(tmp_path) if item["gate"] == "issue_ready"] == ["pending"]


def test_processed_issue_ready_decision_is_never_redelivered(tmp_path, monkeypatch):
    run, sent, _ = _issue_ready_discord(tmp_path, monkeypatch)
    old_message = sent["telegram"]["messageId"]
    _ingest_issue(tmp_path, run, "defer", transport="discord", reference=_discord_ref(old_message), actor=_discord_actor())
    sender = FakeSender("discord")
    result = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send)
    assert result["send_status"] == "decision_recorded"
    assert sender.sent == []


def test_telegram_issue_ready_card_has_no_component_expiry(tmp_path):
    run, sent, _ = _issue_ready_fixture(tmp_path, transport="telegram")
    sender = FakeSender("telegram")
    again = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send)
    assert again["send_status"] == "already_sent"
    assert sender.sent == []
    result = _ingest_issue(
        tmp_path, run, "ready", transport="telegram", reference=_telegram_ref(sent["telegram"]["messageId"]), actor=_telegram_actor()
    )
    assert result["ack"] == "Ready approved"


# --- scheduler -----------------------------------------------------------------------


def test_supervisor_tick_reports_maintenance_failure(tmp_path, monkeypatch, capsys):
    from scripts import production_v1_supervisor

    def _boom(state_dir, *, sender):
        raise RuntimeError("ledger unreadable")

    monkeypatch.setattr(production_v1_supervisor, "maintain_pending_decision_delivery", _boom)
    assert production_v1_supervisor._maintain_decision_delivery(tmp_path, sender=None) is None
    assert "Product Decision delivery maintenance failed: ledger unreadable" in capsys.readouterr().out


def test_supervisor_tick_runs_product_maintenance(tmp_path, capsys):
    from scripts import production_v1_supervisor

    _product_loop_fixture(tmp_path, created=datetime.now(timezone.utc) - timedelta(minutes=25))
    result = production_v1_supervisor._maintain_decision_delivery(tmp_path, DiscordSender(created=datetime.now(timezone.utc)).send)
    assert result["result"] == "redelivered"
    assert "Product Decision delivery maintenance" in capsys.readouterr().out
