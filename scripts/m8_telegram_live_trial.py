import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.openclaw_telegram_render import (
    TELEGRAM_CALLBACK_DATA_MAX_BYTES,
    presentation_has_button_blocks,
    require_telegram_inline_keyboard,
)
from scripts.product_decisions import ProductDecisionError, append_decision
from scripts.telegram_product_decisions import normalize_telegram_response, render_decision_prompt


class LiveTrialError(ValueError):
    pass


CALLBACK_RE = re.compile(r"^m8:v1:(approve|reject|defer):([A-Za-z0-9_.-]{1,80})(?::.*)?$")
PV1_PRODUCT_CALLBACK_RE = re.compile(r"^pv1:product:(approve|reject|defer):([A-Za-z0-9_.-]{1,80})(?::.*)?$")
M8_DECISION_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
# Longest m8 action prefix used with Telegram callback_data.
M8_CALLBACK_APPROVE_PREFIX = "m8:v1:approve:"
M8_DECISION_ID_MAX_BYTES = TELEGRAM_CALLBACK_DATA_MAX_BYTES - len(M8_CALLBACK_APPROVE_PREFIX.encode("utf-8"))


def sanitize_m8_decision_id(raw):
    """Normalize a decision id to Telegram/OpenClaw m8 callback_data constraints.

    Telegram callback_data is limited to 64 bytes. Ingress only accepts
    `[A-Za-z0-9_.-]`. Spaces or other characters cause button presses to surface
    as "This request is no longer active".
    """
    if not isinstance(raw, str) or not raw.strip():
        raise LiveTrialError("decision_id is missing")
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw.strip())
    text = re.sub(r"-{2,}", "-", text).strip("-._")
    if not text or not M8_DECISION_ID_RE.fullmatch(text):
        raise LiveTrialError(f"decision_id is not Telegram-callback-safe: {raw!r}")
    encoded = text.encode("utf-8")
    if len(encoded) <= M8_DECISION_ID_MAX_BYTES:
        return text
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    keep = max(8, M8_DECISION_ID_MAX_BYTES - len(digest) - 1)
    prefix = text[:keep].rstrip("-._")
    shortened = f"{prefix}-{digest}"
    if not M8_DECISION_ID_RE.fullmatch(shortened) or len(shortened.encode("utf-8")) > M8_DECISION_ID_MAX_BYTES:
        shortened = f"DEC-{digest}"
    return shortened


def require_m8_callback_decision_id(decision_id):
    if not isinstance(decision_id, str) or not decision_id:
        raise LiveTrialError("decision_id is missing")
    callback = f"{M8_CALLBACK_APPROVE_PREFIX}{decision_id}"
    if not CALLBACK_RE.fullmatch(callback):
        raise LiveTrialError(f"decision_id is not Telegram-callback-safe: {decision_id!r}")
    if len(callback.encode("utf-8")) > TELEGRAM_CALLBACK_DATA_MAX_BYTES:
        raise LiveTrialError(
            f"decision_id exceeds Telegram callback_data budget ({TELEGRAM_CALLBACK_DATA_MAX_BYTES} bytes): {decision_id!r}"
        )
    return decision_id


def m8_callback_value(action, decision_id):
    require_m8_callback_decision_id(decision_id)
    if action not in {"approve", "reject", "defer"}:
        raise LiveTrialError("malformed callback")
    return f"m8:v1:{action}:{decision_id}"


def _normalize_target(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or "\n" in text or "\r" in text or len(text) > 160:
        return None
    for prefix in ("telegram:", "tg:"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if not text or "\n" in text or "\r" in text or len(text) > 160:
        return None
    return text


def resolve_telegram_target(env=os.environ):
    explicit = _normalize_target(env.get("IDEA_FOUNDRY_TELEGRAM_TARGET"))
    if explicit:
        return explicit
    config_path = env.get("OPENCLAW_CONFIG") or str(Path.home() / ".openclaw" / "openclaw.json")
    try:
        config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise LiveTrialError("Telegram target is not configured") from None
    allow_from = config.get("channels", {}).get("telegram", {}).get("allowFrom")
    if not isinstance(allow_from, list) or len(allow_from) != 1:
        raise LiveTrialError("Telegram target is missing or ambiguous")
    target = _normalize_target(allow_from[0])
    if not target:
        raise LiveTrialError("Telegram target is invalid")
    return target


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _message_reference_from_openclaw(raw):
    try:
        parsed = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
    except (ValueError, json.JSONDecodeError):
        return None
    stack = [parsed]
    while stack:
        current = stack.pop()
        if not isinstance(current, dict):
            continue
        for key in ("messageId", "message_id", "id"):
            value = current.get(key)
            if isinstance(value, int) and value > 0:
                return {"provider": "telegram", "messageId": str(value)}
            if isinstance(value, str) and value and len(value) <= 160 and "\n" not in value and "\r" not in value:
                return {"provider": "telegram", "messageId": value}
        stack.extend(value for value in current.values() if isinstance(value, dict))
        stack.extend(item for value in current.values() if isinstance(value, list) for item in value if isinstance(item, dict))
    return None


def build_handoff_confirmation_context(*, trial_id, decision_id, source_run, work_item_id, observed_at=None):
    return {
        "trial_id": trial_id,
        "decision_id": decision_id,
        "decision_type": "handoff_confirmation",
        "target": {"track": "handoff", "work_item_id": work_item_id, "request_type": "new-project"},
        "source_run": source_run,
        "work_item_id": work_item_id,
        "observed_at": observed_at or _now_iso(),
    }


def live_trial_prompt(context):
    base = render_decision_prompt(context)
    consequence = (
        "Consequence: approval records only a product handoff confirmation for audit. "
        "Rejection records that this handoff is not confirmed. Neither response creates repositories, "
        "creates GitHub Issues, adds agent:ready, mutates Fleet, or grants implementation write approval."
    )
    return f"{base}\n{consequence}"


def build_m8_button_presentation(context):
    decision_id = require_m8_callback_decision_id(context.get("decision_id"))
    blocks = [
        {
            "type": "buttons",
            "buttons": [
                {"label": "✅ 承認", "value": m8_callback_value("approve", decision_id), "style": "success"},
                {"label": "❌ 却下", "value": m8_callback_value("reject", decision_id), "style": "danger"},
            ],
        }
    ]
    # Defer only for bounded Product Decision gates (not Write/Merge/handoff).
    if context.get("decision_type") == "existing_product_improvement_selection":
        blocks.append(
            {
                "type": "buttons",
                "buttons": [
                    {"label": "⏸ 保留", "value": m8_callback_value("defer", decision_id), "style": "secondary"},
                ],
            }
        )
    return {"blocks": blocks}


def parse_m8_callback(callback_value):
    if not isinstance(callback_value, str) or not callback_value:
        raise LiveTrialError("malformed callback")
    if callback_value.startswith("pv1:product:"):
        match = PV1_PRODUCT_CALLBACK_RE.fullmatch(callback_value)
        if not match:
            raise LiveTrialError("malformed callback")
        return {"action": match.group(1), "decision_id": match.group(2)}
    if not callback_value.startswith("m8:"):
        raise LiveTrialError("unknown callback prefix")
    match = CALLBACK_RE.fullmatch(callback_value)
    if not match:
        raise LiveTrialError("malformed callback")
    return {"action": match.group(1), "decision_id": match.group(2)}


def _callback_response_text(action, context):
    target = context["work_item_id"]
    if action == "approve":
        return f"APPROVED {target}"
    if action == "reject":
        return f"REJECTED {target}"
    if action == "defer":
        return f"DEFERRED {target}"
    raise LiveTrialError("malformed callback")


def apply_button_callback(callback_value, *, context, message_reference, human_actor, existing_log):
    parsed = parse_m8_callback(callback_value)
    if parsed["decision_id"] != context.get("decision_id"):
        raise LiveTrialError("unknown decision_id")
    provenance = {
        "transport": "telegram",
        "trial_id": context["trial_id"],
        "prompt_message": message_reference,
        "response_message": message_reference,
        "callback_action": parsed["action"],
        "callback_contract": "m8:v1",
        "raw_response_classification": "button_callback",
        "external_mutations": ["telegram_button_callback"],
        "implementation_authority_granted": False,
    }
    decision = normalize_telegram_response(
        context,
        response_text=_callback_response_text(parsed["action"], context),
        human_actor=human_actor,
        observed_at=context["observed_at"],
        provenance=provenance,
    )
    appended = append_decision(existing_log, decision)
    return {
        "trial_id": context["trial_id"],
        "prompt_message": message_reference,
        "append_status": appended["status"],
        "decision": appended["decision"],
        "decision_log": appended["log"],
        "terminal_message": terminal_resolution_message(context, result=decision["result"]),
    }


def terminal_resolution_message(context, *, result):
    if result == "approved":
        label = "✅ 承認済み"
    elif result == "rejected":
        label = "❌ 却下済み"
    else:
        raise LiveTrialError("terminal result is invalid")
    return {
        "text": "\n".join(
            [
                label,
                f"Decision: {context['decision_type']}",
                f"Decision ID: {context['decision_id']}",
                f"Target: {context['work_item_id']}",
                "This product decision did not grant implementation write approval, add agent:ready, mutate Fleet, create a repository, create a GitHub Issue, start Codex, or approve merge.",
            ]
        ),
        "presentation": {"blocks": []},
    }


def send_prompt_via_openclaw(
    prompt, *, target, runner=subprocess.run, presentation=None, authority=None, decision_context=None
):
    """Send an actionable Human Decision prompt to the current authority transport only.

    ``decision_context`` only enriches the ja-JP Discord card; Telegram ignores it.
    """
    from scripts.human_decision_transport import (
        HumanDecisionTransportError,
        resolve_actionable_transport,
        send_discord_decision_prompt,
    )

    try:
        transport, authority = resolve_actionable_transport(authority)
        if transport == "discord":
            return send_discord_decision_prompt(
                prompt, authority=authority, presentation=presentation, runner=runner, decision_context=decision_context
            )
    except HumanDecisionTransportError as exc:
        raise LiveTrialError(str(exc)) from exc
    target = _normalize_target(target)
    if not target:
        raise LiveTrialError("Telegram target is missing or invalid")
    argv = [
        "openclaw",
        "message",
        "send",
        "--channel",
        "telegram",
        "--target",
        target,
        "--message",
        prompt,
        "--json",
    ]
    if presentation is not None:
        if presentation_has_button_blocks(presentation):
            try:
                require_telegram_inline_keyboard(presentation)
            except ValueError as exc:
                raise LiveTrialError(str(exc)) from exc
        argv.extend(["--presentation", json.dumps(presentation, sort_keys=True, separators=(",", ":"))])
    result = runner(argv, shell=False, text=True, capture_output=True, timeout=30)
    if result.returncode != 0:
        raise LiveTrialError("Telegram prompt send failed")
    return _message_reference_from_openclaw(result.stdout)


def send_m8_button_prompt_via_openclaw(context, *, target, runner=subprocess.run):
    return send_prompt_via_openclaw(
        live_trial_prompt(context),
        target=target,
        runner=runner,
        presentation=build_m8_button_presentation(context),
        decision_context=context,
    )


def _read_messages(payload):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("messages", "result", "items", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = _read_messages(value)
            if nested:
                return nested
    return []


def _message_text(message):
    if not isinstance(message, dict):
        return ""
    for key in ("text", "message", "body", "content"):
        value = message.get(key)
        if isinstance(value, str):
            return value.strip()
    return ""


def _message_id(message):
    if not isinstance(message, dict):
        return None
    for key in ("id", "message_id", "messageId"):
        value = message.get(key)
        if isinstance(value, int) and value > 0:
            return str(value)
        if isinstance(value, str) and value and len(value) <= 160 and "\n" not in value and "\r" not in value:
            return value
    return None


def _human_actor(message):
    actor = {"kind": "telegram_user", "id": "telegram-operator"}
    sender = message.get("from") if isinstance(message, dict) else None
    if isinstance(sender, dict):
        display = sender.get("display_name") or sender.get("name") or sender.get("username")
        if isinstance(display, str) and display.strip() and len(display) <= 160:
            actor["display_name"] = display.strip()
    return actor


def classify_openclaw_read_response(payload, *, context):
    target = context["work_item_id"]
    matches = []
    for message in _read_messages(payload):
        text = _message_text(message)
        upper = text.upper()
        if target in text and (upper.startswith("APPROVE") or upper.startswith("APPROVED") or upper.startswith("REJECT") or upper.startswith("REJECTED")):
            matches.append((message, text))
    if not matches:
        raise LiveTrialError("no matching Telegram response found")
    if len(matches) > 1:
        raise LiveTrialError("ambiguous Telegram response found")
    message, text = matches[0]
    reference = None
    message_id = _message_id(message)
    if message_id:
        reference = {"provider": "telegram", "messageId": message_id}
    return {
        "response_text": text,
        "message_reference": reference,
        "human_actor": _human_actor(message),
        "raw_response_classification": "matched_handoff_confirmation_response",
    }


def read_recent_telegram_messages(*, target, limit=10, after=None, runner=subprocess.run):
    argv = ["openclaw", "message", "read", "--channel", "telegram", "--target", target, "--limit", str(limit), "--json"]
    if after:
        argv.extend(["--after", after])
    result = runner(argv, shell=False, text=True, capture_output=True, timeout=30)
    if result.returncode != 0:
        raise LiveTrialError("Telegram response read failed")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise LiveTrialError("Telegram response read returned malformed JSON") from exc


def run_operator_assisted_trial(*, context, response_text, message_reference, response_reference, human_actor, existing_log):
    provenance = {
        "transport": "telegram",
        "trial_id": context["trial_id"],
        "prompt_message": message_reference,
        "response_message": response_reference,
        "raw_response_classification": "operator_supplied_exact_text",
        "external_mutations": ["telegram_message_send"],
        "implementation_authority_granted": False,
    }
    decision = normalize_telegram_response(
        context,
        response_text=response_text,
        human_actor=human_actor,
        observed_at=context["observed_at"],
        provenance=provenance,
    )
    appended = append_decision(existing_log, decision)
    return {
        "trial_id": context["trial_id"],
        "prompt_message": message_reference,
        "response_message": response_reference,
        "append_status": appended["status"],
        "decision": appended["decision"],
        "decision_log": appended["log"],
    }


def load_log(path):
    log_path = Path(path)
    if not log_path.exists():
        return []
    payload = json.loads(log_path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise LiveTrialError("decision log must contain a JSON array")
    return payload


def write_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run one M8 Telegram product-decision live trial.")
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--decision-id", required=True)
    parser.add_argument("--work-item-id", required=True)
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--telegram-target")
    parser.add_argument("--response-text")
    parser.add_argument("--response-message-id")
    parser.add_argument("--prompt-message-id")
    parser.add_argument("--callback-data")
    parser.add_argument("--decision-log", default="docs/m8-telegram-product-decisions-log.json")
    parser.add_argument("--output", default="docs/m8-telegram-product-decisions-live-closeout.json")
    parser.add_argument("--send-only", action="store_true")
    args = parser.parse_args(argv)

    context = build_handoff_confirmation_context(
        trial_id=args.trial_id,
        decision_id=args.decision_id,
        source_run=args.source_run,
        work_item_id=args.work_item_id,
    )
    prompt = live_trial_prompt(context)
    if args.prompt_message_id:
        message_reference = {"provider": "telegram", "messageId": args.prompt_message_id}
    else:
        message_reference = send_m8_button_prompt_via_openclaw(context, target=args.telegram_target or resolve_telegram_target())
    if args.send_only:
        print(json.dumps({"trial_id": args.trial_id, "prompt_message": message_reference}, sort_keys=True))
        return 0
    if args.callback_data:
        result = apply_button_callback(
            args.callback_data,
            context=context,
            message_reference=message_reference,
            human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
            existing_log=load_log(args.decision_log),
        )
        write_json(args.decision_log, result["decision_log"])
        write_json(args.output, result)
        print(json.dumps({"trial_id": result["trial_id"], "append_status": result["append_status"], "decision_id": result["decision"]["decision_id"]}, sort_keys=True))
        return 0
    if not args.response_text:
        raise LiveTrialError("--response-text is required unless --send-only is used")
    response_reference = {"provider": "telegram", "messageId": args.response_message_id} if args.response_message_id else None
    result = run_operator_assisted_trial(
        context=context,
        response_text=args.response_text,
        message_reference=message_reference,
        response_reference=response_reference,
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=load_log(args.decision_log),
    )
    write_json(args.decision_log, result["decision_log"])
    write_json(args.output, result)
    print(json.dumps({"trial_id": result["trial_id"], "append_status": result["append_status"], "decision_id": result["decision"]["decision_id"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
