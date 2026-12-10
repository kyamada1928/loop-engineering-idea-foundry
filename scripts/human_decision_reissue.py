"""Keep pending idea-foundry Human Decisions actionable on the authority transport.

Covers decisions owned neither by the continuous loop nor by the Issue Ready gate:
completion-feedback Product Decisions and off-path recovery decisions.  A reissue
sends the same canonical decision (same decision id, same callback payloads) as a
fresh card and closes the previous card; it never creates, consumes, or wakes a
decision.
"""

import json
from pathlib import Path

from scripts.human_decision_authority import actionable_transport, load_authority
from scripts.human_decision_transport import decision_fingerprint, discord_redelivery_reason
from scripts.production_v1_telegram_ledger import (
    LEDGER_FILENAME,
    find_notifications,
    mark_notification,
    notification_message_id,
    notification_transport,
    record_telegram_notification,
    supersede_discord_deliveries,
)


PRODUCT_DECISION_LOG = "m8-telegram-product-decisions-log.json"
LOOP_STATE_FILE = "production-v1-continuous-loop-state.json"


class HumanDecisionReissueError(ValueError):
    pass


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def decision_recorded(state_dir, decision_id):
    log = _read_json(Path(state_dir) / PRODUCT_DECISION_LOG)
    return isinstance(log, list) and any(isinstance(item, dict) and item.get("decision_id") == decision_id for item in log)


def reissue_reason(notification, *, authority, now=None):
    """Why a pending card must be replaced on the authority transport, or None."""
    transport = actionable_transport(authority)
    if transport is None:
        return None
    if notification_transport(notification) != transport:
        return "transport-migration"
    if transport == "discord":
        delivery = notification.get("delivery") if isinstance(notification.get("delivery"), dict) else {}
        return discord_redelivery_reason({"provider": "discord", "expiresAt": delivery.get("expires_at")}, now=now)
    return None


def active_notification(state_dir, *, gate, decision_id):
    ledger = Path(state_dir) / LEDGER_FILENAME
    if not ledger.exists():
        return None
    pending = [item for item in find_notifications(ledger, gate=gate, decision_id=decision_id) if item.get("status") == "pending"]
    return pending[-1] if pending else None


def enforce_single_active_card(state_dir, notification):
    if notification_transport(notification) != "discord":
        return []
    return supersede_discord_deliveries(
        Path(state_dir) / LEDGER_FILENAME,
        gate=notification.get("gate"),
        run_id=notification.get("run_id"),
        decision_id=notification.get("decision_id"),
        keep_message_id=notification_message_id(notification),
    )


def reissue_notification(state_dir, notification, *, text, presentation, reason, send, now=None):
    """Send the same decision as a fresh card; close the old card only after the send succeeded."""
    delivery = notification.get("delivery") if isinstance(notification.get("delivery"), dict) else {}
    if reason != "transport-migration" and delivery.get("fingerprint"):
        if delivery["fingerprint"] != decision_fingerprint(presentation):
            return {"result": "blocked", "reason": "fingerprint-mismatch", "decision_id": notification.get("decision_id")}
    reference = send(text, presentation)
    message_id = reference.get("messageId") or reference.get("message_id") if isinstance(reference, dict) else None
    if not message_id:
        raise HumanDecisionReissueError("reissue send result lacks durable delivery identity")
    ledger = Path(state_dir) / LEDGER_FILENAME
    record_telegram_notification(
        ledger,
        gate=notification.get("gate"),
        run_id=notification.get("run_id"),
        decision_id=notification.get("decision_id"),
        work_item_id=notification.get("work_item_id"),
        proposal_id=notification.get("proposal_id"),
        repository=notification.get("repository"),
        telegram={
            "message_id": str(message_id),
            "allowed_sender_id": reference.get("sender_id"),
            "chat_id": reference.get("chat_id") or reference.get("sender_id"),
        },
        pending_context_path=notification.get("pending_context_path"),
        delivery_reference=reference,
        prompt_path=delivery.get("prompt_path"),
    )
    if reason == "transport-migration":
        mark_notification(ledger, notification, status="superseded", terminal_reason="replaced_transport_migration")
    if reference.get("provider") == "discord":
        supersede_discord_deliveries(
            ledger,
            gate=notification.get("gate"),
            run_id=notification.get("run_id"),
            decision_id=notification.get("decision_id"),
            keep_message_id=str(message_id),
            replaced_message_id=notification_message_id(notification) if reason != "transport-migration" else None,
            now=now,
        )
    return {
        "result": "reissued" if reason == "transport-migration" else "redelivered",
        "reason": reason,
        "decision_id": notification.get("decision_id"),
        "gate": notification.get("gate"),
        "message_id": str(message_id),
    }


def _waiting_product_run(state_dir, run_id, decision_id):
    for path in sorted(Path(state_dir).glob("production-v1-run-*-state.json")):
        run = _read_json(path)
        if not isinstance(run, dict) or run.get("run_id") != run_id:
            continue
        context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
        if run.get("state") == "WAITING_PRODUCT_DECISION" and context.get("decision_id") == decision_id:
            return run
    return None


def product_decision_card(context):
    from scripts.m8_telegram_live_trial import build_m8_button_presentation
    from scripts.telegram_product_decisions import render_decision_prompt

    text = "\n".join(context.get("approval_summary") or []) or render_decision_prompt(context)
    return text, build_m8_button_presentation(context)


def reconcile_pending_product_decisions(state_dir, *, send, authority=None, now=None):
    """Reissue pending Product Decisions that the continuous loop does not own.

    A decision qualifies only while its Production V1 run is still
    ``WAITING_PRODUCT_DECISION`` for that decision id and no decision is recorded.
    """
    state_dir = Path(state_dir)
    ledger = state_dir / LEDGER_FILENAME
    if not ledger.exists():
        return []
    authority = load_authority() if authority is None else authority
    if actionable_transport(authority) is None:
        return [{"result": "blocked", "reason": authority.get("reason_code") or "authority-invalid"}]
    loop_state = _read_json(state_dir / LOOP_STATE_FILE)
    loop_pending = (loop_state or {}).get("pending_decision") if isinstance(loop_state, dict) else None
    loop_decision = loop_pending.get("decision_id") if isinstance(loop_pending, dict) else None
    decision_ids = []
    for item in find_notifications(ledger, gate="product"):
        if item.get("status") == "pending" and item.get("decision_id") not in decision_ids:
            decision_ids.append(item.get("decision_id"))
    results = []
    for decision_id in decision_ids:
        if not decision_id or decision_id == loop_decision or decision_recorded(state_dir, decision_id):
            continue
        notification = active_notification(state_dir, gate="product", decision_id=decision_id)
        run = _waiting_product_run(state_dir, notification.get("run_id"), decision_id)
        if run is None:
            continue
        reason = reissue_reason(notification, authority=authority, now=now)
        if reason is None:
            enforce_single_active_card(state_dir, notification)
            continue
        text, presentation = product_decision_card(run["pending_decision_context"])
        try:
            results.append(
                reissue_notification(state_dir, notification, text=text, presentation=presentation, reason=reason, send=send, now=now)
            )
        except Exception as exc:
            results.append({"result": "failed", "reason": reason, "decision_id": decision_id, "error": str(exc)})
    return results
