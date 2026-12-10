import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts.human_decision_authority import authority_path, load_authority
from scripts.human_decision_transport import DISCORD_MESSAGE_LIMIT, decision_fingerprint, resolve_discord_decision_route
from scripts.initial_issue_approval import _telegram_authority
from scripts.m8_callback_ingress import IngressError, ingest_callback_event, ingest_text_reply_event, main
from scripts.m8_telegram_live_trial import LiveTrialError, send_prompt_via_openclaw
from scripts.production_v1_continuous_loop import _attempt_pending_decision_send, _pending_needs_send
from scripts.production_v1_issue_ready import maybe_send_issue_ready_prompt
from scripts.production_v1_runner import advance_run, create_run
from scripts.production_v1_supervisor import supervise_once
from scripts.production_v1_telegram_ledger import load_ledger, record_telegram_notification


GUILD = "1000000000000000005"
HUMAN = "1000000000000000004"
OTHER_USER = "1000000000000000007"
IF_CHANNEL = "1000000000000000009"
OTHER_CHANNEL = "1000000000000000008"
TELEGRAM_OPERATOR = "8000000001"


def _write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _set_authority(transport, *, mode=0o600, document=None):
    path = authority_path()
    payload = document if document is not None else {"schemaVersion": 1, "authorityTransport": transport}
    if document is None and transport == "discord":
        payload["discord"] = {"guildId": GUILD, "allowedUserIds": [HUMAN]}
    if isinstance(payload, str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload, encoding="utf-8")
    else:
        _write_json(path, payload)
    os.chmod(path, mode)
    return path


def _run():
    return create_run(
        run_id="production-v1-20260927-001",
        run_type="existing-project",
        work_item_id="PV1-001-BOOKSHELF-EVO-021",
        repository="kyamada1928/BookShelf",
        product_id="bookshelf",
        proposal_id="PV1-EVO-021",
    )


def _product_context(run):
    return {
        "decision_id": "DEC-PV1-001-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "proposal": {
            "proposal_id": run["proposal_id"],
            "title": "Reading streaks",
            "objective": "Define the smallest reading-streak contract.",
            "proposed_change": "Define the smallest reading-streak contract.",
            "problem_opportunity": "Streaks are listed as unimplemented",
            "risks": ["Scope is unspecified"],
            "dependencies": ["README.md#未実装"],
        },
        "repository": {"full_name": run["repository"]},
        "target": {
            "track": "existing-product",
            "product_id": "bookshelf",
            "proposal_id": run["proposal_id"],
            "repository": run["repository"],
        },
        "observed_at": "2026-09-27T00:00:00Z",
    }


def _discord_ref(message_id="1560000000000000001", channel=IF_CHANNEL, guild=GUILD):
    return {"provider": "discord", "messageId": message_id, "channelId": channel, "guildId": guild}


def _discord_actor(user=HUMAN):
    return {"kind": "discord_user", "id": user}


def _telegram_ref(message_id="701"):
    return {"provider": "telegram", "messageId": message_id}


def _telegram_actor():
    return {"kind": "telegram_user", "id": TELEGRAM_OPERATOR}


def _product_fixture(tmp_path, *, transport):
    run = advance_run(_run())
    context = _product_context(run)
    context_path = _write_json(tmp_path / "production-v1-current-pending-decision-context.json", context)
    log_path = _write_json(tmp_path / "m8-telegram-product-decisions-log.json", [])
    reference = _discord_ref() if transport == "discord" else {**_telegram_ref(), "sender_id": TELEGRAM_OPERATOR}
    record_telegram_notification(
        tmp_path / "production-v1-telegram-notification-ledger.json",
        gate="product",
        run_id=run["run_id"],
        decision_id=context["decision_id"],
        work_item_id=run["work_item_id"],
        proposal_id=run["proposal_id"],
        repository=run["repository"],
        telegram={"message_id": "701", "allowed_sender_id": TELEGRAM_OPERATOR},
        pending_context_path=str(context_path),
        delivery_reference=reference,
    )
    return run, context, context_path, log_path


def _ingest_product(tmp_path, context, context_path, log_path, *, action="approve", transport, reference, actor):
    return ingest_callback_event(
        f"m8:v1:{action}:{context['decision_id']}",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference=reference,
        human_actor=actor,
        observed_at="2026-09-27T01:00:00Z",
        state_dir=tmp_path,
        transport=transport,
    )


def _log(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --- authority resolution -------------------------------------------------------------


def test_missing_authority_file_keeps_telegram_authority():
    authority = load_authority()
    assert authority["ok"] is True
    assert authority["authority_transport"] == "telegram"
    assert authority["source"] == "default"


def test_valid_discord_authority_file_resolves():
    _set_authority("discord")
    authority = load_authority()
    assert authority["ok"] is True
    assert authority["authority_transport"] == "discord"
    assert authority["discord"] == {"guild_id": GUILD, "allowed_user_ids": [HUMAN]}


@pytest.mark.parametrize(
    "document, mode, reason",
    [
        ("{not json", 0o600, "human-decision-authority-invalid"),
        ({"schemaVersion": 1, "authorityTransport": "telegram"}, 0o644, "human-decision-authority-permissions"),
        ({"schemaVersion": 1, "authorityTransport": "discord"}, 0o600, "discord-authority-config-missing"),
        ({"schemaVersion": 1, "authorityTransport": "both"}, 0o600, "human-decision-authority-invalid"),
        (
            {"schemaVersion": 1, "authorityTransport": "telegram", "authorityTransports": ["telegram", "discord"]},
            0o600,
            "human-decision-authority-ambiguous",
        ),
        (
            {"schemaVersion": 1, "authorityTransport": "discord", "discord": {"guildId": GUILD, "allowedUserIds": []}},
            0o600,
            "discord-allowlist-invalid",
        ),
    ],
)
def test_invalid_or_ambiguous_authority_fails_closed(document, mode, reason):
    _set_authority(None, mode=mode, document=document)
    authority = load_authority()
    assert authority["ok"] is False
    assert authority["authority_transport"] is None
    assert authority["reason_code"] == reason


# --- Product Decision ----------------------------------------------------------------


def test_product_telegram_authority_telegram_approve(tmp_path):
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="telegram")
    result = _ingest_product(
        tmp_path, context, context_path, log_path, transport="telegram", reference=_telegram_ref(), actor=_telegram_actor()
    )
    assert result["append_status"] == "appended"
    decision = _log(log_path)[0]
    assert decision["result"] == "selected"
    assert decision["provenance"]["transport"] == "telegram"
    assert decision["provenance"]["external_mutations"] == ["telegram_button_callback"]
    assert decision["human_actor"]["kind"] == "telegram_user"


def test_product_discord_authority_discord_approve(tmp_path):
    _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="discord")
    result = _ingest_product(
        tmp_path, context, context_path, log_path, transport="discord", reference=_discord_ref(), actor=_discord_actor()
    )
    assert result["append_status"] == "appended"
    assert result["ack"] == "Approved"
    decision = _log(log_path)[0]
    assert decision["result"] == "selected"
    assert decision["provenance"]["transport"] == "discord"
    assert decision["provenance"]["external_mutations"] == ["discord_button_callback"]
    assert decision["human_actor"] == {"kind": "discord_user", "id": HUMAN}
    ledger = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")
    assert ledger["notifications"][0]["status"] == "processed"
    assert ledger["notifications"][0]["terminal_reason"] == "product_selected"
    _telegram_authority({**decision, "authorities": decision["authorities"]})


def test_product_telegram_callback_under_discord_authority_is_not_authoritative(tmp_path):
    _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="telegram")
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(
            tmp_path, context, context_path, log_path, transport="telegram", reference=_telegram_ref(), actor=_telegram_actor()
        )
    assert excinfo.value.reason_code == "not-authoritative"
    assert "NOT_AUTHORITATIVE" in excinfo.value.ack
    assert _log(log_path) == []


def test_product_discord_callback_under_telegram_authority_is_not_authoritative(tmp_path):
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="discord")
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(
            tmp_path, context, context_path, log_path, transport="discord", reference=_discord_ref(), actor=_discord_actor()
        )
    assert excinfo.value.reason_code == "not-authoritative"
    assert _log(log_path) == []


def test_authority_check_runs_before_decision_lookup(tmp_path):
    missing_context = tmp_path / "missing-context.json"
    missing_log = tmp_path / "missing-log.json"
    with pytest.raises(IngressError) as excinfo:
        ingest_callback_event(
            "m8:v1:approve:DEC-UNKNOWN",
            pending_context_path=missing_context,
            decision_log_path=missing_log,
            message_reference=_discord_ref(),
            human_actor=_discord_actor(),
            state_dir=tmp_path,
            transport="discord",
        )
    assert excinfo.value.reason_code == "not-authoritative"
    assert not missing_log.exists()


@pytest.mark.parametrize("transport", ["telegram", "discord"])
def test_invalid_authority_fails_closed_for_both_transports(tmp_path, transport):
    _set_authority(None, document={"schemaVersion": 1, "authorityTransport": "discord"})
    _, context, context_path, log_path = _product_fixture(tmp_path, transport=transport)
    reference = _discord_ref() if transport == "discord" else _telegram_ref()
    actor = _discord_actor() if transport == "discord" else _telegram_actor()
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(tmp_path, context, context_path, log_path, transport=transport, reference=reference, actor=actor)
    assert excinfo.value.reason_code == "not-authoritative"
    assert _log(log_path) == []


@pytest.mark.parametrize(
    "reference, actor, reason",
    [
        (_discord_ref(), _discord_actor(OTHER_USER), "user-not-allowed"),
        (_discord_ref(guild="1000000000000000006"), _discord_actor(), "guild-mismatch"),
        (_discord_ref(channel=OTHER_CHANNEL), _discord_actor(), "channel-mismatch"),
        (_discord_ref(message_id="1560000000000000999"), _discord_actor(), "message-mismatch"),
        ({"provider": "discord", "channelId": IF_CHANNEL, "guildId": GUILD}, _discord_actor(), "delivery-unbound"),
    ],
)
def test_product_discord_binding_fails_closed(tmp_path, reference, actor, reason):
    _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="discord")
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(tmp_path, context, context_path, log_path, transport="discord", reference=reference, actor=actor)
    assert excinfo.value.reason_code == reason
    assert _log(log_path) == []


def test_product_discord_callback_without_recorded_discord_delivery_fails_closed(tmp_path):
    _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="telegram")
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(
            tmp_path, context, context_path, log_path, transport="discord", reference=_discord_ref(), actor=_discord_actor()
        )
    assert excinfo.value.reason_code == "transport-mismatch"
    assert _log(log_path) == []
    (tmp_path / "production-v1-telegram-notification-ledger.json").unlink()
    with pytest.raises(IngressError) as excinfo:
        _ingest_product(
            tmp_path, context, context_path, log_path, transport="discord", reference=_discord_ref(), actor=_discord_actor()
        )
    assert excinfo.value.reason_code == "delivery-unbound"


@pytest.mark.parametrize("transport", ["telegram", "discord"])
def test_product_defer_has_same_canonical_semantics_on_both_transports(tmp_path, transport):
    if transport == "discord":
        _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(tmp_path, transport=transport)
    reference = _discord_ref() if transport == "discord" else _telegram_ref()
    actor = _discord_actor() if transport == "discord" else _telegram_actor()
    result = _ingest_product(
        tmp_path, context, context_path, log_path, action="defer", transport=transport, reference=reference, actor=actor
    )
    assert result["ack"] == "Deferred"
    decision = _log(log_path)[0]
    assert decision["result"] == "deferred"
    assert decision["authorities"]["implementation_write_approved"] is False
    ledger = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")
    assert ledger["notifications"][0]["terminal_reason"] == "product_deferred"


def test_emergency_text_reply_is_rejected_under_discord_authority(tmp_path):
    _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="telegram")
    with pytest.raises(IngressError) as excinfo:
        ingest_text_reply_event(
            text="承認",
            reply_to_message_id="701",
            sender_id=TELEGRAM_OPERATOR,
            pending_context_path=context_path,
            decision_log_path=log_path,
            state_dir=tmp_path,
        )
    assert excinfo.value.reason_code == "not-authoritative"
    assert _log(log_path) == []


def test_cli_accepts_bound_discord_callback(tmp_path, capsys):
    _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="discord")
    code = main(
        [
            "--callback-data",
            f"m8:v1:reject:{context['decision_id']}",
            "--pending-context",
            str(context_path),
            "--decision-log",
            str(log_path),
            "--output",
            str(tmp_path / "out.json"),
            "--state-dir",
            str(tmp_path),
            "--transport",
            "discord",
            "--discord-message-id",
            "1560000000000000001",
            "--discord-channel-id",
            IF_CHANNEL,
            "--discord-guild-id",
            GUILD,
            "--discord-user-id",
            HUMAN,
        ]
    )
    output = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0
    assert output["append_status"] == "appended"
    assert output["ack"] == "Rejected"
    assert _log(log_path)[0]["result"] == "rejected"


def test_cli_rejects_discord_callback_under_telegram_authority(tmp_path, capsys):
    _, context, context_path, log_path = _product_fixture(tmp_path, transport="discord")
    code = main(
        [
            "--callback-data",
            f"m8:v1:approve:{context['decision_id']}",
            "--pending-context",
            str(context_path),
            "--decision-log",
            str(log_path),
            "--state-dir",
            str(tmp_path),
            "--transport",
            "discord",
            "--discord-message-id",
            "1560000000000000001",
            "--discord-channel-id",
            IF_CHANNEL,
            "--discord-guild-id",
            GUILD,
            "--discord-user-id",
            HUMAN,
        ]
    )
    output = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 2
    assert output["reason_code"] == "not-authoritative"
    assert _log(log_path) == []


# --- Issue Ready ---------------------------------------------------------------------


class FakeSender:
    def __init__(self, transport):
        self.transport = transport
        self.sent = []
        self.next_id = 1560000000000000100 if transport == "discord" else 900

    def send(self, prompt):
        message_id = str(self.next_id)
        self.next_id += 1
        self.sent.append(prompt)
        if self.transport == "discord":
            return _discord_delivery(message_id)
        return {"provider": "telegram", "messageId": message_id, "sender_id": TELEGRAM_OPERATOR}


def _discord_delivery(message_id, *, created=None, ttl_ms=86_400_000):
    created = created or datetime.now(timezone.utc)
    return {
        **_discord_ref(message_id=message_id),
        "createdAt": created.isoformat().replace("+00:00", "Z"),
        "expiresAt": (created + timedelta(milliseconds=ttl_ms)).isoformat().replace("+00:00", "Z"),
        "componentTtlMs": ttl_ms,
    }


def openclaw_discord_send_stdout(message_id, *, channel=IF_CHANNEL, sent_at_ms=1790522728664):
    """Reply shape of `openclaw message send --channel discord --json` (captured live 2026-09-28)."""
    raw = {"channel": "discord", "messageId": message_id, "channelId": channel}
    return json.dumps(
        {
            "action": "send",
            "channel": "discord",
            "dryRun": False,
            "handledBy": "core",
            "messageId": message_id,
            "payload": {
                "channel": "discord",
                "to": f"channel:{channel}",
                "via": "direct",
                "mediaUrl": None,
                "result": {
                    "receipt": {
                        "primaryPlatformMessageId": message_id,
                        "platformMessageIds": [message_id],
                        "parts": [{"platformMessageId": message_id, "kind": "card", "index": 0, "raw": raw}],
                        "sentAt": sent_at_ms,
                        "raw": [raw],
                    },
                    "messageId": message_id,
                    "channel": "discord",
                },
                "deliveryStatus": "sent",
                "payloadOutcomes": [{"index": 0, "status": "sent", "resultCount": 1}],
            },
        },
        indent=2,
    )


def _issue_ready_fixture(tmp_path, *, transport):
    run = advance_run(_run())
    context = _product_context(run)
    run["pending_decision_context"] = context
    _write_json(tmp_path / "production-v1-current-pending-decision-context.json", context)
    _write_json(tmp_path / "m8-telegram-product-decisions-log.json", [])
    _write_json(tmp_path / "production-v1-issue-ready-decisions-log.json", [])
    product_decision = {
        "decision_id": context["decision_id"],
        "source_run": run["run_id"],
        "decision_type": context["decision_type"],
        "result": "selected",
        "work_item_id": run["work_item_id"],
        "target": context["target"],
        "authorities": {"implementation_write_approved": False, "agent_ready_allowed": False},
    }
    after_product = supervise_once(
        run,
        {"product_decisions": [product_decision], "fleet_status": "ACTIVE"},
        root=tmp_path,
        create_issue=lambda draft: (_ for _ in ()).throw(AssertionError("product must not create Issue")),
    )["run"]
    assert after_product["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    sender = FakeSender(transport)
    sent = maybe_send_issue_ready_prompt(after_product, root=tmp_path, state_dir=tmp_path, sender=sender.send)
    return run, sent, sender


def _ingest_issue(tmp_path, run, action, *, transport, reference, actor):
    return ingest_callback_event(
        f"pv1:issue:{action}:{run['run_id']}",
        pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
        decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
        message_reference=reference,
        human_actor=actor,
        observed_at="2026-09-27T02:00:00Z",
        state_dir=tmp_path,
        transport=transport,
    )


def test_issue_ready_telegram_authority_telegram_ready(tmp_path):
    run, sent, sender = _issue_ready_fixture(tmp_path, transport="telegram")
    message_id = sent["telegram"]["messageId"]
    result = _ingest_issue(tmp_path, run, "ready", transport="telegram", reference=_telegram_ref(message_id), actor=_telegram_actor())
    assert result["ack"] == "Ready approved"
    assert result["decision"]["provenance"]["transport"] == "telegram"


def test_issue_ready_discord_authority_discord_ready(tmp_path):
    _set_authority("discord")
    run, sent, sender = _issue_ready_fixture(tmp_path, transport="discord")
    ledger = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")
    assert ledger["notifications"][-1]["transport"] == "discord"
    assert ledger["notifications"][-1]["delivery"]["channel_id"] == IF_CHANNEL
    message_id = sent["telegram"]["messageId"]
    result = _ingest_issue(tmp_path, run, "ready", transport="discord", reference=_discord_ref(message_id), actor=_discord_actor())
    assert result["ack"] == "Ready approved"
    decision = result["decision"]
    assert decision["result"] == "ready"
    assert decision["provenance"]["transport"] == "discord"
    assert decision["provenance"]["external_mutations"] == ["discord_button_callback"]
    assert decision["human_actor"] == {"kind": "discord_user", "id": HUMAN}
    ledger = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")
    assert ledger["notifications"][-1]["status"] == "processed"


def test_issue_ready_reverse_transport_is_not_authoritative(tmp_path):
    run, sent, _ = _issue_ready_fixture(tmp_path, transport="telegram")
    with pytest.raises(IngressError) as excinfo:
        _ingest_issue(tmp_path, run, "ready", transport="discord", reference=_discord_ref(), actor=_discord_actor())
    assert excinfo.value.reason_code == "not-authoritative"
    _set_authority("discord")
    with pytest.raises(IngressError) as excinfo:
        _ingest_issue(
            tmp_path, run, "ready", transport="telegram", reference=_telegram_ref(sent["telegram"]["messageId"]), actor=_telegram_actor()
        )
    assert excinfo.value.reason_code == "not-authoritative"
    assert _log(tmp_path / "production-v1-issue-ready-decisions-log.json") == []


@pytest.mark.parametrize("transport", ["telegram", "discord"])
def test_issue_ready_defer_has_same_canonical_semantics_on_both_transports(tmp_path, transport):
    if transport == "discord":
        _set_authority("discord")
    run, sent, _ = _issue_ready_fixture(tmp_path, transport=transport)
    message_id = sent["telegram"]["messageId"]
    reference = _discord_ref(message_id) if transport == "discord" else _telegram_ref(message_id)
    actor = _discord_actor() if transport == "discord" else _telegram_actor()
    result = _ingest_issue(tmp_path, run, "defer", transport=transport, reference=reference, actor=actor)
    assert result["ack"] == "Deferred"
    assert result["decision"]["result"] == "deferred"
    assert result["decision"]["authorities"]["agent_ready_authorized"] is False


def test_issue_ready_discord_wrong_channel_fails_closed(tmp_path):
    _set_authority("discord")
    run, sent, _ = _issue_ready_fixture(tmp_path, transport="discord")
    reference = _discord_ref(sent["telegram"]["messageId"], channel=OTHER_CHANNEL)
    with pytest.raises(IngressError) as excinfo:
        _ingest_issue(tmp_path, run, "ready", transport="discord", reference=reference, actor=_discord_actor())
    assert excinfo.value.reason_code == "channel-mismatch"
    assert _log(tmp_path / "production-v1-issue-ready-decisions-log.json") == []


# --- Authority-aware delivery --------------------------------------------------------


class RecordingRunner:
    def __init__(self, stdout):
        self.calls = []
        self.stdout = stdout

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=self.stdout, stderr="")


def _registry(tmp_path, *, channel=IF_CHANNEL):
    path = _write_json(
        tmp_path / "fleet-registry.json",
        {
            "schemaVersion": 1,
            "repositories": [
                {
                    "identity": "kyamada1928/idea-foundry",
                    "owner": "kyamada1928",
                    "repo": "idea-foundry",
                    "repoKey": "idea-foundry",
                    "state": "ACTIVE",
                    "discordChannelId": channel,
                },
                {
                    "identity": "kyamada1928/BookShelf",
                    "owner": "kyamada1928",
                    "repo": "BookShelf",
                    "repoKey": "bookshelf",
                    "state": "ACTIVE",
                    "discordChannelId": OTHER_CHANNEL,
                },
            ],
        },
    )
    return path


def test_discord_authority_sends_actionable_card_only_to_discord(tmp_path, monkeypatch):
    _set_authority("discord")
    monkeypatch.setenv("IDEA_FOUNDRY_FLEET_REGISTRY", str(_registry(tmp_path)))
    monkeypatch.setenv("OPENCLAW_CONFIG_PATH", str(tmp_path / "missing-openclaw.json"))
    runner = RecordingRunner(openclaw_discord_send_stdout("1560000000000000200"))
    presentation = {"blocks": [{"type": "buttons", "buttons": [{"label": "承認", "value": "m8:v1:approve:DEC-1"}]}]}
    reference = send_prompt_via_openclaw("x" * 5000, target="8000000001", runner=runner, presentation=presentation)
    assert reference == {
        "provider": "discord",
        "messageId": "1560000000000000200",
        "channelId": IF_CHANNEL,
        "guildId": GUILD,
        "createdAt": "2026-09-27T15:25:28.664Z",
        "expiresAt": "2026-09-27T15:55:28.664Z",
        "componentTtlMs": 1_800_000,
        "fingerprint": decision_fingerprint(presentation),
    }
    assert len(runner.calls) == 1
    argv = runner.calls[0]
    assert argv[argv.index("--channel") + 1] == "discord"
    assert argv[argv.index("--target") + 1] == f"channel:{IF_CHANNEL}"
    assert "telegram" not in argv
    assert len(argv[argv.index("--message") + 1]) <= DISCORD_MESSAGE_LIMIT


def test_telegram_authority_sends_actionable_card_only_to_telegram(tmp_path):
    runner = RecordingRunner(json.dumps({"messageId": 702}))
    reference = send_prompt_via_openclaw("prompt", target="8000000001", runner=runner, presentation=None)
    assert reference == {"provider": "telegram", "messageId": "702"}
    argv = runner.calls[0]
    assert argv[argv.index("--channel") + 1] == "telegram"
    assert "discord" not in argv


def test_invalid_authority_sends_no_actionable_card(tmp_path):
    _set_authority(None, document="{broken")
    runner = RecordingRunner("{}")
    with pytest.raises(LiveTrialError):
        send_prompt_via_openclaw("prompt", target="8000000001", runner=runner)
    assert runner.calls == []


def test_discord_route_fails_closed_when_channel_is_shared(tmp_path):
    with pytest.raises(ValueError, match="shared"):
        resolve_discord_decision_route(registry_path=_registry(tmp_path, channel=OTHER_CHANNEL))


def _pending_loop_state(run, context, *, delivered):
    return {
        "pending_decision": {
            "decision_id": context["decision_id"],
            "run_id": run["run_id"],
            "telegram_send_state": "sent",
            "telegram": delivered,
        }
    }


def test_replacement_product_card_goes_to_discord_only_after_cutover(tmp_path):
    run, context, context_path, _ = _product_fixture(tmp_path, transport="telegram")
    loop_state = _pending_loop_state(run, context, delivered={"provider": "telegram", "messageId": "701"})
    assert _pending_needs_send(loop_state["pending_decision"]) is False
    _set_authority("discord")
    assert _pending_needs_send(loop_state["pending_decision"]) is True
    discord = FakeSender("discord")
    telegram = FakeSender("telegram")
    _attempt_pending_decision_send(tmp_path, loop_state, {"text": "product"}, sender=discord.send)
    assert len(discord.sent) == 1 and telegram.sent == []
    notifications = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")["notifications"]
    assert [(item["transport"], item["status"]) for item in notifications] == [("telegram", "superseded"), ("discord", "pending")]
    assert notifications[0]["terminal_reason"] == "replaced_transport_migration"
    assert _pending_needs_send(loop_state["pending_decision"]) is False


def test_replacement_product_card_goes_to_telegram_only_under_telegram_authority(tmp_path):
    run, context, _, _ = _product_fixture(tmp_path, transport="discord")
    loop_state = _pending_loop_state(run, context, delivered=_discord_ref())
    assert _pending_needs_send(loop_state["pending_decision"]) is True
    telegram = FakeSender("telegram")
    _attempt_pending_decision_send(tmp_path, loop_state, {"text": "product"}, sender=telegram.send)
    notifications = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")["notifications"]
    assert [(item["transport"], item["status"]) for item in notifications] == [("discord", "superseded"), ("telegram", "pending")]


def test_invalid_authority_does_not_trigger_replacement(tmp_path):
    run, context, _, _ = _product_fixture(tmp_path, transport="telegram")
    loop_state = _pending_loop_state(run, context, delivered={"provider": "telegram", "messageId": "701"})
    _set_authority(None, document="{broken")
    assert _pending_needs_send(loop_state["pending_decision"]) is False


def test_issue_ready_replacement_moves_to_discord_and_old_telegram_card_is_superseded(tmp_path):
    run, sent, _ = _issue_ready_fixture(tmp_path, transport="telegram")
    old_message = sent["telegram"]["messageId"]
    _set_authority("discord")
    discord = FakeSender("discord")
    replaced = maybe_send_issue_ready_prompt(sent["run"], root=tmp_path, state_dir=tmp_path, sender=discord.send)
    assert replaced["send_status"] == "replaced"
    assert len(discord.sent) == 1
    assert "non-authoritative transport" in discord.sent[0]["text"]
    notifications = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")["notifications"]
    issue = [item for item in notifications if item["gate"] == "issue_ready"]
    assert [(item["transport"], item["status"]) for item in issue] == [("telegram", "superseded"), ("discord", "pending")]
    again = maybe_send_issue_ready_prompt(replaced["run"], root=tmp_path, state_dir=tmp_path, sender=discord.send)
    assert again["send_status"] == "already_sent"
    new_message = replaced["telegram"]["messageId"]
    result = _ingest_issue(tmp_path, run, "ready", transport="discord", reference=_discord_ref(new_message), actor=_discord_actor())
    assert result["ack"] == "Ready approved"
    assert old_message != new_message
