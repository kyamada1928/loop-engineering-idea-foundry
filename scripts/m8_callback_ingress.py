import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.human_decision_authority import TRANSPORTS, load_authority, transport_may_consume
from scripts.m8_telegram_live_trial import LiveTrialError, parse_m8_callback
from scripts.product_decisions import ProductDecisionError, append_decision, validate_decision
from scripts.production_v1_issue_ready import (
    DEFAULT_DECISION_LOG as DEFAULT_ISSUE_READY_LOG,
    DEFAULT_OUTPUT as DEFAULT_ISSUE_READY_OUTPUT,
    DEFAULT_PENDING_CONTEXT as DEFAULT_ISSUE_READY_PENDING,
    IssueReadyError,
    ingest_issue_ready_callback,
    parse_pv1_issue_callback,
)
from scripts.production_v1_telegram_ledger import (
    discord_delivery_expired,
    find_notifications,
    ledger_path as resolve_ledger_path,
    mark_notification,
    notification_message_id,
    notification_transport,
)
from scripts.runtime_state import RuntimeStateError, atomic_write_json, prepare_runtime_state, resolve_state_dir, resolve_state_file
from scripts.telegram_product_decisions import normalize_telegram_response


DEFAULT_PENDING_CONTEXT = Path("docs/production-v1-current-pending-decision-context.json")
DEFAULT_DECISION_LOG = Path("docs/m8-telegram-product-decisions-log.json")
DEFAULT_OUTPUT = Path("docs/production-v1-product-decision-callback.json")


class IngressError(ValueError):
    def __init__(self, message, reason_code="ingress-failed", ack="This request is no longer active"):
        super().__init__(message)
        self.reason_code = reason_code
        self.ack = ack


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path, payload):
    atomic_write_json(path, payload)


def _load_pending_context(path):
    path = Path(path)
    if not path.exists():
        raise IngressError("pending context is required", reason_code="pending-missing")
    context = _read_json(path)
    if not isinstance(context, dict):
        raise IngressError("pending context is required", reason_code="pending-missing")
    required = ("decision_id", "decision_type", "source_run", "work_item_id", "target")
    missing = [name for name in required if not context.get(name)]
    if missing:
        raise IngressError(f"pending context missing required fields: {', '.join(missing)}", reason_code="pending-missing")
    return context


def _load_log(path):
    path = Path(path)
    if not path.exists():
        return []
    payload = _read_json(path)
    if not isinstance(payload, list):
        raise IngressError("decision log must contain a JSON array")
    return payload


def _target_label(context):
    target = context.get("target") if isinstance(context.get("target"), dict) else {}
    decision_type = context.get("decision_type")
    if decision_type == "existing_product_improvement_selection":
        return target.get("proposal_id")
    if decision_type == "new_product_candidate_selection":
        return target.get("candidate_id")
    if decision_type == "handoff_confirmation":
        return target.get("work_item_id")
    if decision_type == "repository_creation_approval":
        return target.get("repository")
    if decision_type == "initial_issue_approval":
        return target.get("work_item_id")
    if decision_type == "continuous_loop_recovery":
        return target.get("incident_id") or target.get("repository")
    return None


def _callback_response_text(action, context):
    target = _target_label(context)
    if not isinstance(target, str) or not target:
        raise IngressError("target identity is missing")
    if context.get("decision_type") in {"initial_issue_approval", "continuous_loop_recovery", "handoff_confirmation", "repository_creation_approval"}:
        if action == "approve":
            return f"APPROVED {target}"
        if action == "reject":
            return f"REJECTED {target}"
        raise IngressError("malformed callback")
    if action == "approve":
        return f"SELECTED {target}"
    if action == "reject":
        return f"REJECTED {target}"
    if action == "defer":
        return f"DEFERRED {target}"
    raise IngressError("malformed callback")


def _product_ack(append_status, action=None):
    if append_status == "replayed":
        return "Already processed"
    if action == "defer":
        return "Deferred"
    if action == "reject":
        return "Rejected"
    return "Approved"


def _issue_ready_ack(result):
    if result.get("append_status") == "replayed":
        return "Already processed"
    decision_result = (result.get("decision") or {}).get("result")
    if decision_result == "ready":
        return "Ready approved"
    if decision_result == "deferred":
        return "Deferred"
    if decision_result == "rejected":
        return "Rejected"
    return "Already processed"


def _transport_label(transport):
    return "Discord" if transport == "discord" else "Telegram"


def _require_authority(transport, *, authority, kit_state_root, message_reference, human_actor):
    """Authority gate that runs before any decision lookup or mutation."""
    if transport not in TRANSPORTS:
        raise IngressError("unknown Human Decision transport", reason_code="transport-invalid")
    authority = load_authority(kit_state_root) if authority is None else authority
    if not transport_may_consume(authority, transport):
        raise IngressError(
            f"{_transport_label(transport)} is not the Human Decision authority",
            reason_code="not-authoritative",
            ack=f"NOT_AUTHORITATIVE — {_transport_label(transport)} is not the Human Decision authority; decision not consumed",
        )
    if transport != "discord":
        return authority
    discord = authority.get("discord") or {}
    reference = message_reference if isinstance(message_reference, dict) else {}
    actor = human_actor if isinstance(human_actor, dict) else {}
    if actor.get("kind") != "discord_user" or str(actor.get("id") or "") not in discord.get("allowed_user_ids", []):
        raise IngressError("Discord user is not allowed", reason_code="user-not-allowed", ack="Not allowed")
    if str(reference.get("guildId") or "") != discord.get("guild_id"):
        raise IngressError("Discord guild mismatch", reason_code="guild-mismatch", ack="Not allowed")
    if not reference.get("messageId") or not reference.get("channelId"):
        raise IngressError("Discord delivery identity is required", reason_code="delivery-unbound")
    return authority


def _bind_notification(notification, *, transport, message_reference, human_actor):
    if notification_transport(notification) != transport:
        raise IngressError(
            f"{_transport_label(transport)} callback does not match the recorded delivery transport",
            reason_code="transport-mismatch",
        )
    reference = message_reference if isinstance(message_reference, dict) else {}
    actual_message = reference.get("messageId")
    if transport == "discord":
        delivery = notification.get("delivery") if isinstance(notification.get("delivery"), dict) else {}
        if not delivery.get("message_id") or str(delivery["message_id"]) != str(actual_message or ""):
            raise IngressError("Discord message identity mismatch", reason_code="message-mismatch")
        if not delivery.get("channel_id") or str(delivery["channel_id"]) != str(reference.get("channelId") or ""):
            raise IngressError("Discord channel identity mismatch", reason_code="channel-mismatch")
        return
    telegram = notification.get("telegram") if isinstance(notification.get("telegram"), dict) else {}
    expected_message = telegram.get("message_id")
    if expected_message and actual_message and str(expected_message) != str(actual_message):
        raise IngressError("Telegram message identity mismatch", reason_code="message-mismatch")
    expected_sender = telegram.get("allowed_sender_id")
    actual_sender = (human_actor or {}).get("id") if isinstance(human_actor, dict) else None
    if expected_sender and actual_sender and str(expected_sender) != str(actual_sender):
        raise IngressError("Telegram sender identity mismatch", reason_code="sender-mismatch")


STALE_DELIVERY_ACK = "This card was replaced or expired — use the latest card. Decision not consumed"


def _reject_inactive_notification(notification, *, transport):
    """A superseded card never consumes; a Discord card also stops at its component expiry."""
    if transport == "discord" and (
        notification.get("status") == "superseded"
        or (notification.get("status") == "pending" and discord_delivery_expired(notification))
    ):
        raise IngressError("Discord card was replaced or expired", reason_code="stale-delivery", ack=STALE_DELIVERY_ACK)
    if notification.get("status") == "superseded":
        raise IngressError(
            f"{_transport_label(transport)} notification is no longer active", reason_code="notification-superseded"
        )


def _clicked_discord_notification(matches, message_reference):
    actual = (message_reference or {}).get("messageId") if isinstance(message_reference, dict) else None
    if not actual:
        return None
    return next(
        (
            item
            for item in reversed(matches)
            if notification_transport(item) == "discord" and (notification_message_id(item) or "") == str(actual)
        ),
        None,
    )


def _find_context_for_decision(state_dir, decision_id):
    """Locate a durable decision context that matches decision_id (concurrent decisions safe)."""
    state_dir = resolve_state_dir(state_dir)
    candidates = []
    patterns = (
        "*pending*decision*context*.json",
        "completion-feedback-*-product-decision-prompt.json",
        "production-v1-run-*-state.json",
        "production-v1-run-completion-*-state.json",
    )
    for pattern in patterns:
        for path in sorted(state_dir.glob(pattern)):
            try:
                payload = _read_json(path)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("decision_id") == decision_id:
                candidates.append(payload)
                continue
            nested = payload.get("decision_context")
            if isinstance(nested, dict) and nested.get("decision_id") == decision_id:
                candidates.append(nested)
                continue
            pending = payload.get("pending_decision_context")
            if isinstance(pending, dict) and pending.get("decision_id") == decision_id:
                candidates.append(pending)
    if not candidates:
        return None
    return candidates[-1]


def _resolve_product_context(parsed, pending_context_path, *, transport, state_dir, ledger_path, message_reference, human_actor):
    path = resolve_ledger_path(state_dir, ledger_path)
    notification = None
    if path and path.exists():
        matches = []
        for gate in ("product", "recovery"):
            matches.extend(find_notifications(path, gate=gate, decision_id=parsed["decision_id"]))
        pending = [item for item in matches if item.get("status") == "pending"]
        notification = pending[-1] if pending else (matches[-1] if matches else None)
        if transport == "discord":
            notification = _clicked_discord_notification(matches, message_reference) or notification
    if transport == "discord" and notification is None:
        raise IngressError("no Discord delivery is recorded for this decision", reason_code="delivery-unbound")
    context_path = pending_context_path
    if notification and notification.get("pending_context_path"):
        context_path = notification["pending_context_path"]
    context = None
    if notification:
        _reject_inactive_notification(notification, transport=transport)
        _bind_notification(notification, transport=transport, message_reference=message_reference, human_actor=human_actor)
        try:
            context = _load_pending_context(context_path)
        except IngressError:
            context = None
        if not context or context.get("decision_id") != parsed["decision_id"]:
            context = _find_context_for_decision(state_dir or Path(context_path).parent, parsed["decision_id"])
        if not context or context.get("decision_id") != parsed["decision_id"]:
            raise IngressError(
                "pending context does not match decision_id (concurrent decision overwrite)",
                reason_code="context-mismatch",
                ack="This request is no longer active; wait for a fresh decision message",
            )
        return context, notification, path
    context = _load_pending_context(pending_context_path)
    if parsed["decision_id"] != context.get("decision_id"):
        alt = _find_context_for_decision(state_dir or Path(pending_context_path).parent, parsed["decision_id"])
        if alt and alt.get("decision_id") == parsed["decision_id"]:
            return alt, None, path
        raise IngressError("unknown decision_id", reason_code="unknown-decision")
    return context, None, path


def ingest_callback_event(
    callback_value,
    *,
    pending_context_path=DEFAULT_PENDING_CONTEXT,
    decision_log_path=DEFAULT_DECISION_LOG,
    output_path=None,
    message_reference=None,
    human_actor=None,
    observed_at=None,
    issue_ready_pending_context_path=DEFAULT_ISSUE_READY_PENDING,
    issue_ready_log_path=DEFAULT_ISSUE_READY_LOG,
    issue_ready_output_path=DEFAULT_ISSUE_READY_OUTPUT,
    state_dir=None,
    ledger_path=None,
    provenance_overrides=None,
    transport="telegram",
    authority=None,
    kit_state_root=None,
):
    message_reference = message_reference or {"provider": transport}
    human_actor = human_actor or {"kind": f"{transport}_user", "id": "openclaw-callback"}
    _require_authority(
        transport,
        authority=authority,
        kit_state_root=kit_state_root,
        message_reference=message_reference,
        human_actor=human_actor,
    )
    if (message_reference.get("provider") or transport) != transport:
        raise IngressError("message reference transport mismatch", reason_code="transport-mismatch")
    if isinstance(callback_value, str) and callback_value.startswith("pv1:issue:"):
        pending = issue_ready_pending_context_path
        log = issue_ready_log_path
        if pending_context_path and Path(pending_context_path) != DEFAULT_PENDING_CONTEXT:
            if Path(pending_context_path).name.endswith("issue-ready-context.json") or "issue-ready" in Path(pending_context_path).name:
                pending = pending_context_path
        if decision_log_path and Path(decision_log_path) != DEFAULT_DECISION_LOG:
            if "issue-ready" in Path(decision_log_path).name:
                log = decision_log_path
        path = resolve_ledger_path(state_dir, ledger_path)
        try:
            parsed_issue = parse_pv1_issue_callback(callback_value)
        except IssueReadyError as exc:
            raise IngressError(str(exc), reason_code="malformed-callback") from exc
        notification = None
        if path and path.exists():
            matches = find_notifications(path, gate="issue_ready", run_id=parsed_issue["run_id"])
            actual = (message_reference or {}).get("messageId") if isinstance(message_reference, dict) else None
            if actual:
                notification = next(
                    (item for item in reversed(matches) if (notification_message_id(item) or "") == str(actual)),
                    None,
                )
                if matches and notification is None:
                    raise IngressError(
                        f"{_transport_label(transport)} message identity mismatch", reason_code="message-mismatch"
                    )
            else:
                notification = next(
                    (item for item in reversed(matches) if item.get("status") == "pending"),
                    matches[-1] if matches else None,
                )
            if notification and notification.get("pending_context_path"):
                pending = notification["pending_context_path"]
            if notification:
                _bind_notification(notification, transport=transport, message_reference=message_reference, human_actor=human_actor)
                _reject_inactive_notification(notification, transport=transport)
        if transport == "discord" and notification is None:
            raise IngressError("no Discord delivery is recorded for this decision", reason_code="delivery-unbound")
        try:
            result = ingest_issue_ready_callback(
                callback_value,
                pending_context_path=pending,
                decision_log_path=log,
                output_path=output_path,
                message_reference=message_reference,
                human_actor=human_actor,
                observed_at=observed_at,
                state_dir=state_dir,
            )
        except IssueReadyError as exc:
            reason = "conflicting-decision" if "conflict" in str(exc) else "ingress-failed"
            ack = "Conflicting decision already recorded" if reason == "conflicting-decision" else "This request is no longer active"
            raise IngressError(str(exc), reason_code=reason, ack=ack) from exc
        result["ack"] = _issue_ready_ack(result)
        if path and result.get("append_status") == "appended":
            matches = find_notifications(
                path,
                gate="issue_ready",
                run_id=parsed_issue["run_id"],
                message_id=message_reference.get("messageId"),
                transport=transport,
            )
            if matches:
                mark_notification(path, matches[-1], status="processed", terminal_reason="issue_ready")
        return result
    try:
        parsed = parse_m8_callback(callback_value)
    except LiveTrialError as exc:
        message = str(exc)
        if "malformed" in message or "unknown callback" in message:
            raise IngressError(
                message,
                reason_code="malformed-callback",
                ack="Button payload is invalid; wait for a fresh decision message",
            ) from exc
        raise IngressError(message, reason_code="ingress-failed") from exc
    context, notification, path = _resolve_product_context(
        parsed,
        pending_context_path,
        transport=transport,
        state_dir=state_dir,
        ledger_path=ledger_path,
        message_reference=message_reference,
        human_actor=human_actor,
    )
    provenance = {
        "transport": transport,
        "trial_id": context.get("trial_id") or context["source_run"],
        "prompt_message": message_reference,
        "response_message": message_reference,
        "callback_action": parsed["action"],
        "callback_contract": "m8:v1",
        "raw_response_classification": "button_callback",
        "external_mutations": [f"{transport}_button_callback"],
        "implementation_authority_granted": False,
        "clean_run_eligible": True,
    }
    if provenance_overrides:
        provenance.update(provenance_overrides)
    try:
        normalized = normalize_telegram_response(
            context,
            response_text=_callback_response_text(parsed["action"], context),
            human_actor=human_actor,
            observed_at=observed_at or context.get("observed_at") or _now_iso(),
            provenance=provenance,
        )
        existing_log = _load_log(decision_log_path)
        for item in existing_log:
            if item.get("decision_id") != normalized["decision_id"]:
                continue
            if item.get("result") == normalized["result"]:
                replay = {
                    "schema_version": 1,
                    "callback_value": callback_value,
                    "append_status": "replayed",
                    "ack": "Already processed",
                    "decision": item,
                    "decision_log": existing_log,
                    "terminal_message": {
                        "text": f"Decision {context['decision_id']} {item.get('result')}",
                        "presentation": {"blocks": []},
                    },
                }
                if output_path:
                    _write_json(output_path, replay)
                return replay
            raise ProductDecisionError("conflicting duplicate decision")
        from scripts.product_decision_invalidation import load_invalidated_decision_ids

        appended = append_decision(
            existing_log,
            normalized,
            invalidated_decision_ids=load_invalidated_decision_ids(decision_log_path),
        )
    except ProductDecisionError as exc:
        reason = "conflicting-decision" if "conflict" in str(exc) else "ingress-failed"
        ack = "Conflicting decision already recorded" if reason == "conflicting-decision" else "This request is no longer active"
        raise IngressError(str(exc), reason_code=reason, ack=ack) from exc
    result = {
        "schema_version": 1,
        "callback_value": callback_value,
        "append_status": appended["status"],
        "ack": _product_ack(appended["status"], parsed["action"]),
        "decision": appended["decision"],
        "decision_log": appended["log"],
        "terminal_message": {
            "text": f"Decision {context['decision_id']} {appended['decision']['result']}",
            "presentation": {"blocks": []},
        },
    }
    _write_json(decision_log_path, appended["log"])
    if output_path:
        _write_json(output_path, result)
    if path and notification and appended["status"] == "appended":
        if parsed["action"] == "approve":
            terminal_reason = "product_selected"
        elif parsed["action"] == "defer":
            terminal_reason = "product_deferred"
        else:
            terminal_reason = "product_rejected"
        mark_notification(path, notification, status="processed", terminal_reason=terminal_reason)
    return result


def _loop_product_notification(state_dir, reply_to_message_id):
    path = Path(state_dir) / "production-v1-continuous-loop-state.json"
    if not path.exists():
        return None
    try:
        state = _read_json(path)
    except (OSError, json.JSONDecodeError):
        return None
    pending = state.get("pending_decision") if isinstance(state, dict) else None
    if not isinstance(pending, dict):
        return None
    telegram = pending.get("telegram") if isinstance(pending.get("telegram"), dict) else {}
    message_id = telegram.get("messageId") or telegram.get("message_id")
    if not message_id or str(message_id) != str(reply_to_message_id):
        return None
    context_rel = pending.get("current_pending_context_path") or pending.get("pending_context_path") or "production-v1-current-pending-decision-context.json"
    return {
        "gate": "product",
        "run_id": pending.get("run_id"),
        "decision_id": pending.get("decision_id"),
        "telegram": {
            "message_id": str(message_id),
            "allowed_sender_id": telegram.get("sender_id") or telegram.get("allowed_sender_id"),
        },
        "pending_context_path": str(resolve_state_file(context_rel, state_dir)),
        "status": "pending",
    }


def ingest_text_reply_event(
    text,
    *,
    reply_to_message_id,
    sender_id,
    pending_context_path=DEFAULT_PENDING_CONTEXT,
    decision_log_path=DEFAULT_DECISION_LOG,
    output_path=None,
    observed_at=None,
    state_dir=None,
    ledger_path=None,
    authority=None,
    kit_state_root=None,
):
    _require_authority(
        "telegram",
        authority=authority,
        kit_state_root=kit_state_root,
        message_reference={"provider": "telegram"},
        human_actor={"kind": "telegram_user", "id": sender_id},
    )
    if not reply_to_message_id:
        raise IngressError("reply binding is required", reason_code="reply-missing")
    stripped = (text or "").strip()
    if stripped not in {"承認", "却下"}:
        raise IngressError("unsupported emergency text reply", reason_code="text-invalid")
    path = resolve_ledger_path(state_dir, ledger_path)
    matches = (
        find_notifications(path, message_id=str(reply_to_message_id), transport="telegram") if path and path.exists() else []
    )
    notification = matches[-1] if matches else _loop_product_notification(state_dir, reply_to_message_id)
    if not notification:
        raise IngressError("reply binding message is unknown", reason_code="message-mismatch")
    if notification.get("gate") != "product":
        raise IngressError("text reply gate mismatch: not a product notification", reason_code="gate-mismatch")
    action = "approve" if stripped == "承認" else "reject"
    callback_value = f"m8:v1:{action}:{notification['decision_id']}"
    context_path = notification.get("pending_context_path") or pending_context_path
    return ingest_callback_event(
        callback_value,
        pending_context_path=context_path,
        decision_log_path=decision_log_path,
        output_path=output_path,
        message_reference={"provider": "telegram", "messageId": str(reply_to_message_id)},
        human_actor={"kind": "telegram_user", "id": sender_id},
        observed_at=observed_at,
        state_dir=state_dir,
        ledger_path=path,
        authority=authority,
        kit_state_root=kit_state_root,
        provenance_overrides={
            "raw_response_classification": "emergency_text_reply",
            "callback_contract": "m8:v1-emergency-text",
            "clean_run_eligible": False,
            "external_mutations": ["telegram_emergency_text_reply"],
        },
    )


def load_product_decision_observations(decision_log_path=DEFAULT_DECISION_LOG):
    decisions = []
    try:
        log = _load_log(decision_log_path)
    except (json.JSONDecodeError, OSError, IngressError):
        return {"product_decisions": []}
    for item in log:
        try:
            decisions.append(validate_decision(item))
        except ProductDecisionError:
            continue
    from scripts.product_decision_invalidation import load_invalidated_decision_ids

    return {
        "product_decisions": decisions,
        "invalidated_product_decision_ids": load_invalidated_decision_ids(decision_log_path),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Ingest a trusted OpenClaw Human Decision callback (Telegram or Discord) into the canonical decision logs."
    )
    parser.add_argument("--callback-data")
    parser.add_argument("--text-reply", action="store_true")
    parser.add_argument("--text")
    parser.add_argument("--reply-to-message-id")
    parser.add_argument("--pending-context", default=str(DEFAULT_PENDING_CONTEXT))
    parser.add_argument("--decision-log", default=str(DEFAULT_DECISION_LOG))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--issue-ready-pending-context", default=str(DEFAULT_ISSUE_READY_PENDING))
    parser.add_argument("--issue-ready-log", default=str(DEFAULT_ISSUE_READY_LOG))
    parser.add_argument("--issue-ready-output", default=str(DEFAULT_ISSUE_READY_OUTPUT))
    parser.add_argument("--state-dir", help="runtime state dir; defaults to the canonical state root (docs/ is a deprecated alias)")
    parser.add_argument("--telegram-message-id")
    parser.add_argument("--telegram-sender-id")
    parser.add_argument("--transport", choices=TRANSPORTS, default="telegram")
    parser.add_argument("--discord-message-id")
    parser.add_argument("--discord-channel-id")
    parser.add_argument("--discord-guild-id")
    parser.add_argument("--discord-user-id")
    parser.add_argument("--kit-state-root")
    parser.add_argument("--observed-at")
    args = parser.parse_args(argv)
    try:
        state_dir = prepare_runtime_state(args.state_dir)
    except RuntimeStateError as exc:
        print(f"runtime state unavailable: {exc}", file=sys.stderr)
        print(json.dumps({"append_status": "failed", "reason_code": "runtime-state-unavailable", "ack": None}, sort_keys=True))
        return 2
    args.state_dir = str(state_dir)
    for name in ("pending_context", "decision_log", "output", "issue_ready_pending_context", "issue_ready_log", "issue_ready_output"):
        setattr(args, name, str(resolve_state_file(getattr(args, name), state_dir)))
    try:
        if args.text_reply:
            if args.transport != "telegram":
                raise IngressError("text replies are accepted only from Telegram", reason_code="transport-invalid")
            result = ingest_text_reply_event(
                args.text,
                reply_to_message_id=args.reply_to_message_id,
                sender_id=args.telegram_sender_id or "openclaw-callback",
                pending_context_path=args.pending_context,
                decision_log_path=args.decision_log,
                output_path=args.output,
                observed_at=args.observed_at,
                state_dir=args.state_dir,
                kit_state_root=args.kit_state_root,
            )
        else:
            if not args.callback_data:
                raise IngressError("callback-data is required", reason_code="malformed-callback")
            if args.transport == "discord":
                message_reference = {
                    "provider": "discord",
                    "messageId": args.discord_message_id,
                    "channelId": args.discord_channel_id,
                    "guildId": args.discord_guild_id,
                }
                human_actor = {"kind": "discord_user", "id": args.discord_user_id}
            else:
                message_reference = {"provider": "telegram"}
                if args.telegram_message_id:
                    message_reference["messageId"] = args.telegram_message_id
                human_actor = {"kind": "telegram_user", "id": args.telegram_sender_id or "openclaw-callback"}
            output_path = args.output
            if args.callback_data.startswith("pv1:issue:") and Path(args.output).name == DEFAULT_OUTPUT.name:
                output_path = args.issue_ready_output
            result = ingest_callback_event(
                args.callback_data,
                pending_context_path=args.pending_context,
                decision_log_path=args.decision_log,
                output_path=output_path,
                message_reference=message_reference,
                human_actor=human_actor,
                observed_at=args.observed_at,
                issue_ready_pending_context_path=args.issue_ready_pending_context,
                issue_ready_log_path=args.issue_ready_log,
                issue_ready_output_path=args.issue_ready_output,
                state_dir=args.state_dir,
                transport=args.transport,
                kit_state_root=args.kit_state_root,
            )
    except IngressError as exc:
        print(json.dumps({"append_status": "failed", "reason_code": exc.reason_code, "ack": exc.ack}, sort_keys=True))
        return 2
    print(
        json.dumps(
            {
                "append_status": result["append_status"],
                "decision_id": result["decision"]["decision_id"],
                "ack": result.get("ack"),
                "gate": "issue_ready" if str(result.get("callback_value") or "").startswith("pv1:issue:") else "product",
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
