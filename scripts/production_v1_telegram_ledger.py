import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from scripts.runtime_state import atomic_write_json, resolve_state_file


LEDGER_FILENAME = "production-v1-telegram-notification-ledger.json"

DELIVERY_ACTIVE = "active"
DELIVERY_SUPERSEDED = "superseded"
DELIVERY_EXPIRED = "expired"
DELIVERY_ABANDONED = "abandoned"
DELIVERY_RESOLVED = "resolved"
_DELIVERY_STATE_FOR_STATUS = {"pending": DELIVERY_ACTIVE, "superseded": DELIVERY_SUPERSEDED, "processed": DELIVERY_RESOLVED}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _atomic_json(path, payload):
    atomic_write_json(path, payload)


def ledger_path(state_dir, ledger_path=None):
    if ledger_path:
        return Path(ledger_path)
    if state_dir:
        return Path(state_dir) / LEDGER_FILENAME
    return None


def load_ledger(path):
    path = Path(path)
    if not path.exists():
        return {"schema_version": 1, "notifications": []}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("notifications"), list):
        return {"schema_version": 1, "notifications": []}
    return payload


def save_ledger(path, ledger):
    _atomic_json(path, ledger)
    return ledger


def notification_transport(notification):
    """Delivery transport of a ledger notification; legacy records are Telegram."""
    if not isinstance(notification, dict):
        return None
    return notification.get("transport") or "telegram"


def notification_message_id(notification):
    if not isinstance(notification, dict):
        return None
    if notification_transport(notification) == "discord":
        delivery = notification.get("delivery") if isinstance(notification.get("delivery"), dict) else {}
        value = delivery.get("message_id")
    else:
        telegram = notification.get("telegram") if isinstance(notification.get("telegram"), dict) else {}
        value = telegram.get("message_id")
    return str(value) if value not in (None, "") else None


def record_telegram_notification(
    path,
    *,
    gate,
    run_id,
    decision_id,
    work_item_id=None,
    proposal_id=None,
    repository=None,
    telegram=None,
    sent_at=None,
    pending_context_path=None,
    delivery_reference=None,
    prompt_path=None,
):
    """Record an actionable Human Decision notification.

    ``delivery_reference`` is the raw sender result; a Discord reference records a
    Discord delivery binding (with its component lifecycle) instead of the Telegram
    message binding.
    """
    reference = delivery_reference if isinstance(delivery_reference, dict) else {}
    ledger = load_ledger(path)
    if reference.get("provider") == "discord":
        message_id = str(reference.get("messageId") or reference.get("message_id") or "")
        previous = [
            item
            for item in ledger["notifications"]
            if isinstance(item, dict)
            and notification_transport(item) == "discord"
            and item.get("gate") == gate
            and item.get("run_id") == run_id
            and item.get("decision_id") == decision_id
        ]
        binding = {
            "transport": "discord",
            "telegram": None,
            "delivery": {
                "transport": "discord",
                "message_id": message_id or None,
                "channel_id": reference.get("channelId"),
                "guild_id": reference.get("guildId"),
                "attempt": len(previous) + 1,
                "state": DELIVERY_ACTIVE,
                "created_at": reference.get("createdAt"),
                "expires_at": reference.get("expiresAt"),
                "component_ttl_ms": reference.get("componentTtlMs"),
                "fingerprint": reference.get("fingerprint"),
                "prompt_path": str(prompt_path) if prompt_path else None,
            },
        }
        notification_key = f"discord:{message_id or 'unknown'}"
    else:
        telegram = telegram or {}
        message_id = str(telegram.get("message_id") or telegram.get("messageId") or "")
        binding = {
            "transport": "telegram",
            "telegram": {
                "message_id": message_id or None,
                "chat_id": telegram.get("chat_id") or telegram.get("chatId"),
                "allowed_sender_id": telegram.get("allowed_sender_id") or telegram.get("sender_id"),
            },
        }
        notification_key = message_id or "unknown"
    notification = {
        "notification_id": f"ntf:{gate}:{run_id}:{notification_key}",
        "gate": gate,
        "run_id": run_id,
        "decision_id": decision_id,
        "work_item_id": work_item_id,
        "proposal_id": proposal_id,
        "repository": repository,
        **binding,
        "pending_context_path": pending_context_path,
        "sent_at": sent_at or _now_iso(),
        "status": "pending",
        "processed_at": None,
        "terminal_reason": None,
    }
    ledger["notifications"].append(notification)
    save_ledger(path, ledger)
    return notification


def discord_delivery_expired(notification, *, now=None):
    """True when a Discord delivery's recorded component expiry has passed."""
    if notification_transport(notification) != "discord":
        return False
    delivery = notification.get("delivery") if isinstance(notification.get("delivery"), dict) else {}
    try:
        expires_at = datetime.fromisoformat(str(delivery.get("expires_at")).replace("Z", "+00:00"))
    except ValueError:
        return False
    return expires_at <= (now or datetime.now(timezone.utc))


def _rebase_runtime_paths(item, state_dir):
    """Older ledgers embed absolute docs/ paths; dereference them inside the ledger's state dir."""
    pending_context_path = item.get("pending_context_path")
    delivery = item.get("delivery") if isinstance(item.get("delivery"), dict) else None
    prompt_path = delivery.get("prompt_path") if delivery else None
    rebased_context = str(resolve_state_file(pending_context_path, state_dir)) if pending_context_path else pending_context_path
    rebased_prompt = str(resolve_state_file(prompt_path, state_dir)) if prompt_path else prompt_path
    if rebased_context == pending_context_path and rebased_prompt == prompt_path:
        return item
    item = copy.deepcopy(item)
    item["pending_context_path"] = rebased_context
    if delivery:
        item["delivery"]["prompt_path"] = rebased_prompt
    return item


def find_notifications(path, *, gate=None, decision_id=None, run_id=None, message_id=None, transport=None):
    ledger = load_ledger(path)
    state_dir = Path(path).parent
    matches = []
    for item in ledger.get("notifications") or []:
        if not isinstance(item, dict):
            continue
        if gate and item.get("gate") != gate:
            continue
        if decision_id and item.get("decision_id") != decision_id:
            continue
        if run_id and item.get("run_id") != run_id:
            continue
        if transport and notification_transport(item) != transport:
            continue
        if message_id and (notification_message_id(item) or "") != str(message_id):
            continue
        matches.append(_rebase_runtime_paths(item, state_dir))
    return matches


def mark_notification(path, notification, *, status, terminal_reason=None, processed_at=None, delivery_state=None):
    ledger = load_ledger(path)
    notification_id = notification.get("notification_id") if isinstance(notification, dict) else notification
    for item in ledger.get("notifications") or []:
        if item.get("notification_id") != notification_id:
            continue
        item["status"] = status
        item["processed_at"] = processed_at or _now_iso()
        item["terminal_reason"] = terminal_reason
        if notification_transport(item) == "discord" and isinstance(item.get("delivery"), dict):
            item["delivery"]["state"] = delivery_state or _DELIVERY_STATE_FOR_STATUS.get(status, status)
        break
    save_ledger(path, ledger)
    return ledger


def supersede_discord_deliveries(path, *, gate, run_id, decision_id, keep_message_id, replaced_message_id=None, now=None):
    """Enforce one active Discord card per decision: close every other pending Discord delivery.

    ``replaced_message_id`` is the card the gate was bound to before this send; it becomes
    ``expired`` (component expiry passed) or ``superseded``.  Any other pending Discord
    delivery never became the bound card (crash between send and gate update) and is
    ``abandoned``.
    """
    closed = []
    for item in find_notifications(path, gate=gate, run_id=run_id, decision_id=decision_id, transport="discord"):
        message_id = notification_message_id(item)
        if item.get("status") != "pending" or message_id == str(keep_message_id or ""):
            continue
        if message_id != str(replaced_message_id or ""):
            state, reason = DELIVERY_ABANDONED, "abandoned_unbound_delivery"
        elif discord_delivery_expired(item, now=now):
            state, reason = DELIVERY_EXPIRED, "replaced_component_expiry"
        else:
            state, reason = DELIVERY_SUPERSEDED, "replaced_component_expiry"
        mark_notification(path, item, status="superseded", terminal_reason=reason, delivery_state=state)
        closed.append({"notification_id": item.get("notification_id"), "state": state})
    return closed
