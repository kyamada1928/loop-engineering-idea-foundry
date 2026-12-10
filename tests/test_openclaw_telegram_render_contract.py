import json
import os
import subprocess
from pathlib import Path

import pytest

from scripts.m8_telegram_live_trial import build_m8_button_presentation, send_prompt_via_openclaw
from scripts.openclaw_telegram_render import (
    BUTTON_DELIVERY,
    callback_data_values,
    render_telegram_inline_keyboard,
    require_telegram_inline_keyboard,
)
from scripts.production_v1_issue_ready import build_issue_ready_presentation, maybe_send_issue_ready_prompt
from scripts.production_v1_runner import advance_run, create_run
from scripts.production_v1_supervisor import supervise_once
from scripts.production_v1_telegram_ledger import load_ledger


OPENCLAW_DIST = Path("/opt/homebrew/lib/node_modules/openclaw/dist")
OPENCLAW_RENDER_PROBE = r"""
import { l as normalizeMessagePresentation } from '%s/payload-C0zJd_02.js';
import { t as resolveTelegramInlineButtons } from '%s/button-types-B2h0t2EL.js';
import { n as adaptMessagePresentationForChannel } from '%s/interactive-BgW8Fssg.js';
import { i as telegramOutbound } from '%s/outbound-adapter-CF1CXHOf.js';
const presentation = JSON.parse(process.env.OPENCLAW_PRESENTATION);
const adapted = adaptMessagePresentationForChannel({
  presentation: normalizeMessagePresentation(presentation),
  capabilities: telegramOutbound.presentationCapabilities,
});
const rows = resolveTelegramInlineButtons({ presentation: adapted }) || [];
const inline_keyboard = rows.map((row) => row.map((button) => {
  const next = { text: button.text };
  if (button.callback_data) next.callback_data = button.callback_data;
  if (button.url) next.url = button.url;
  return next;
}));
process.stdout.write(JSON.stringify({ inline_keyboard }));
"""


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _run(run_id="production-v1-20260824-010"):
    return create_run(
        run_id=run_id,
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
            "problem_opportunity": "Follow relationships are listed as unimplemented",
            "proposed_change": "Define the smallest follow-graph contract.",
            "objective": "Define the smallest follow-graph contract.",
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
    }


def _waiting_issue_ready(tmp_path, run_id="production-v1-20260824-010"):
    run = advance_run(_run(run_id))
    run["pending_decision_context"] = _product_context(run)
    return supervise_once(
        run,
        {
            "product_decisions": [{"decision_id": "DEC-PV1-010-PRODUCT-001", "result": "selected", "source_run": run["run_id"]}],
            "fleet_status": "ACTIVE",
        },
        root=tmp_path,
    )["run"]


def test_issue_ready_presentation_is_supported_openclaw_action_schema():
    presentation = build_issue_ready_presentation(_run())
    assert [block["type"] for block in presentation["blocks"]] == ["buttons", "buttons", "buttons", "buttons"]
    for block in presentation["blocks"]:
        assert len(block["buttons"]) == 1
        button = block["buttons"][0]
        assert "label" in button and "value" in button
        assert button["value"].startswith("pv1:issue:")


def test_legacy_three_buttons_one_block_renders_one_cramped_row():
    presentation = {
        "blocks": [
            {
                "type": "buttons",
                "buttons": [
                    {"label": "Create Issue + Ready", "value": "pv1:issue:ready:production-v1-20260824-010", "style": "success"},
                    {"label": "Reject", "value": "pv1:issue:reject:production-v1-20260824-010", "style": "danger"},
                    {"label": "Duplicate", "value": "pv1:issue:duplicate:production-v1-20260824-010", "style": "secondary"},
                ],
            }
        ]
    }
    markup = render_telegram_inline_keyboard(presentation)
    assert markup["inline_keyboard"] == [
        [
            {"text": "Create Issue + Ready", "callback_data": "pv1:issue:ready:production-v1-20260824-010"},
            {"text": "Reject", "callback_data": "pv1:issue:reject:production-v1-20260824-010"},
            {"text": "Duplicate", "callback_data": "pv1:issue:duplicate:production-v1-20260824-010"},
        ]
    ]


def test_issue_ready_telegram_payload_has_one_button_per_row_and_exact_callbacks():
    run = _run()
    markup = require_telegram_inline_keyboard(build_issue_ready_presentation(run))
    assert markup["inline_keyboard"] == [
        [{"text": "Create Issue + Ready", "callback_data": "pv1:issue:ready:production-v1-20260824-010"}],
        [{"text": "Reject", "callback_data": "pv1:issue:reject:production-v1-20260824-010"}],
        [{"text": "Duplicate", "callback_data": "pv1:issue:duplicate:production-v1-20260824-010"}],
        [{"text": "Defer", "callback_data": "pv1:issue:defer:production-v1-20260824-010"}],
    ]
    assert callback_data_values(markup) == [
        "pv1:issue:ready:production-v1-20260824-010",
        "pv1:issue:reject:production-v1-20260824-010",
        "pv1:issue:duplicate:production-v1-20260824-010",
        "pv1:issue:defer:production-v1-20260824-010",
    ]


def test_product_buttons_still_render_inline_keyboard():
    presentation = build_m8_button_presentation(
        {"decision_id": "DEC-PV1-010-PRODUCT-001", "decision_type": "existing_product_improvement_selection"}
    )
    markup = require_telegram_inline_keyboard(presentation)
    assert markup["inline_keyboard"] == [
        [
            {"text": "✅ 承認", "callback_data": "m8:v1:approve:DEC-PV1-010-PRODUCT-001"},
            {"text": "❌ 却下", "callback_data": "m8:v1:reject:DEC-PV1-010-PRODUCT-001"},
        ],
        [
            {"text": "⏸ 保留", "callback_data": "m8:v1:defer:DEC-PV1-010-PRODUCT-001"},
        ],
    ]


def test_send_refuses_button_presentation_that_cannot_render(tmp_path):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)

        class Result:
            returncode = 0
            stdout = '{"messageId":"1"}'
            stderr = ""

        return Result()

    with pytest.raises(Exception, match="inline_keyboard"):
        send_prompt_via_openclaw(
            "Issue Review",
            target="8000000001",
            runner=fake_run,
            presentation={"blocks": [{"type": "buttons", "buttons": [{"label": "Ready"}]}]},
        )
    assert calls == []


def test_send_passes_presentation_only_after_render_contract():
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)

        class Result:
            returncode = 0
            stdout = '{"messageId":"701"}'
            stderr = ""

        return Result()

    reference = send_prompt_via_openclaw(
        "Issue Review",
        target="8000000001",
        runner=fake_run,
        presentation=build_issue_ready_presentation(_run()),
    )
    assert reference["messageId"] == "701"
    presentation = json.loads(calls[0][calls[0].index("--presentation") + 1])
    assert render_telegram_inline_keyboard(presentation)["inline_keyboard"]


@pytest.mark.skipif(not OPENCLAW_DIST.exists(), reason="installed OpenClaw is not present")
def test_local_render_matches_installed_openclaw_2026_7():
    presentation = build_issue_ready_presentation(_run())
    local = render_telegram_inline_keyboard(presentation)
    probe = OPENCLAW_RENDER_PROBE % (OPENCLAW_DIST, OPENCLAW_DIST, OPENCLAW_DIST, OPENCLAW_DIST)
    result = subprocess.run(
        ["node", "--input-type=module", "-e", probe],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "OPENCLAW_PRESENTATION": json.dumps(presentation, separators=(",", ":"))},
    )
    assert result.returncode == 0, result.stderr
    installed = json.loads(result.stdout)
    assert installed["inline_keyboard"] == local["inline_keyboard"]


def test_buttonless_sent_issue_ready_is_replaced_exactly_once(tmp_path):
    run = _waiting_issue_ready(tmp_path)
    run["issue_ready_gate"] = {
        "telegram_send_state": "sent",
        "telegram": {"provider": "telegram", "messageId": "613", "sender_id": "8000000001"},
    }
    sends = []

    def sender(prompt):
        sends.append(prompt)
        return {"provider": "telegram", "messageId": "620", "sender_id": "8000000001"}

    first = maybe_send_issue_ready_prompt(run, root=tmp_path, state_dir=tmp_path, sender=sender)
    second = maybe_send_issue_ready_prompt(first["run"], root=tmp_path, state_dir=tmp_path, sender=sender)
    assert first["send_status"] == "replaced"
    assert first["telegram"]["messageId"] == "620"
    assert first["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert first["run"]["pending_gate"]["gate"] == "agent_ready_confirmation"
    assert first["run"]["issue_ready_gate"]["button_delivery"] == BUTTON_DELIVERY
    assert first["run"]["issue_ready_gate"]["replacement_send_state"] == "sent"
    assert first["run"]["issue_ready_gate"]["superseded_telegram"]["messageId"] == "613"
    assert second["send_status"] == "already_sent"
    assert len(sends) == 1
    assert sends[0]["telegram_render_contract"]["inline_keyboard"][0][0]["callback_data"] == "pv1:issue:ready:production-v1-20260824-010"
    pending = json.loads((tmp_path / "production-v1-current-pending-issue-ready-context.json").read_text(encoding="utf-8"))
    assert pending["telegram"]["messageId"] == "620"
    assert pending["accepted_message_ids"] == ["620"]
    assert pending["run_id"] == "production-v1-20260824-010"
    assert pending["proposal_id"] == "PV1-EVO-014"
    assert pending["work_item_id"] == "PV1-010-BOOKSHELF-EVO-014"
    ledger = load_ledger(tmp_path / "production-v1-telegram-notification-ledger.json")
    statuses = {item["telegram"]["message_id"]: item["status"] for item in ledger["notifications"]}
    assert statuses["613"] == "superseded"
    assert statuses["620"] == "pending"


def test_restart_does_not_duplicate_replacement(tmp_path):
    run = _waiting_issue_ready(tmp_path)
    run["issue_ready_gate"] = {
        "telegram_send_state": "sent",
        "telegram": {"provider": "telegram", "messageId": "613", "sender_id": "8000000001"},
    }
    sends = []
    sender = lambda prompt: sends.append(prompt) or {"provider": "telegram", "messageId": "621", "sender_id": "8000000001"}
    replaced = maybe_send_issue_ready_prompt(run, root=tmp_path, state_dir=tmp_path, sender=sender)
    reloaded = json.loads(json.dumps(replaced["run"]))
    again = maybe_send_issue_ready_prompt(reloaded, root=tmp_path, state_dir=tmp_path, sender=sender)
    third = maybe_send_issue_ready_prompt(again["run"], root=tmp_path, state_dir=tmp_path, sender=sender)
    assert [item["send_status"] for item in (replaced, again, third)] == ["replaced", "already_sent", "already_sent"]
    assert len(sends) == 1
    assert again["run"]["issue_ready_gate"]["telegram"]["messageId"] == "621"


def test_superseded_613_is_stale_and_replacement_617_is_accepted(tmp_path):
    from scripts.m8_callback_ingress import IngressError, ingest_callback_event

    run = _waiting_issue_ready(tmp_path)
    run["issue_ready_gate"] = {
        "telegram_send_state": "sent",
        "telegram": {"provider": "telegram", "messageId": "613", "sender_id": "8000000001"},
    }
    replaced = maybe_send_issue_ready_prompt(
        run,
        root=tmp_path,
        state_dir=tmp_path,
        sender=lambda prompt: {"provider": "telegram", "messageId": "622", "sender_id": "8000000001"},
    )
    with pytest.raises(IngressError, match="no longer active") as stale:
        ingest_callback_event(
            "pv1:issue:ready:production-v1-20260824-010",
            pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
            decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
            message_reference={"provider": "telegram", "messageId": "613"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
            state_dir=tmp_path,
        )
    accepted = ingest_callback_event(
        "pv1:issue:ready:production-v1-20260824-010",
        pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
        decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
        message_reference={"provider": "telegram", "messageId": "622"},
        human_actor={"kind": "telegram_user", "id": "8000000001"},
        state_dir=tmp_path,
    )
    assert stale.value.ack == "This request is no longer active"
    assert stale.value.reason_code == "notification-superseded"
    assert accepted["append_status"] == "appended"
    assert accepted["ack"] == "Ready approved"
    assert replaced["run"]["pending_gate"]["gate"] == "agent_ready_confirmation"
    assert replaced["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"


def test_unrelated_stale_notification_fails_closed(tmp_path):
    from scripts.m8_callback_ingress import IngressError, ingest_callback_event

    run = _waiting_issue_ready(tmp_path)
    maybe_send_issue_ready_prompt(
        run,
        root=tmp_path,
        state_dir=tmp_path,
        sender=lambda prompt: {"provider": "telegram", "messageId": "623", "sender_id": "8000000001"},
    )
    with pytest.raises(IngressError, match="message"):
        ingest_callback_event(
            "pv1:issue:ready:production-v1-20260824-010",
            pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
            decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
            message_reference={"provider": "telegram", "messageId": "999"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
            state_dir=tmp_path,
        )
    with pytest.raises(IngressError):
        ingest_callback_event(
            "pv1:issue:ready:production-v1-20260824-009",
            pending_context_path=tmp_path / "production-v1-current-pending-issue-ready-context.json",
            decision_log_path=tmp_path / "production-v1-issue-ready-decisions-log.json",
            message_reference={"provider": "telegram", "messageId": "623"},
            human_actor={"kind": "telegram_user", "id": "8000000001"},
            state_dir=tmp_path,
        )
