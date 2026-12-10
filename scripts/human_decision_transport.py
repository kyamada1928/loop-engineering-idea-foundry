"""Authority-aware delivery of idea-foundry Human Decision cards.

Actionable decision cards go only to the current authority transport.  Under Discord
authority every idea-foundry decision is posted to the Fleet-routed idea-foundry
channel; the canonical decision identity stays in the callback payload, never in the
Discord message id.
"""

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.discord_presentation import DEFAULT_DISCORD_LOCALE, DISCORD_TRUNCATION_MARK_JA, present_discord_decision
from scripts.fleet_registry import DEFAULT_FLEET_REGISTRY_PATH
from scripts.human_decision_authority import actionable_transport, load_authority


DEFAULT_DISCORD_REPO_KEY = "idea-foundry"
DISCORD_MESSAGE_LIMIT = 2000
DEFAULT_DISCORD_COMPONENT_TTL_MS = 30 * 60 * 1000
MAX_DISCORD_COMPONENT_TTL_MS = 24 * 60 * 60 * 1000
REDELIVER_MARGIN_SECONDS = 10 * 60
_SNOWFLAKE_RE = re.compile(r"[0-9]{17,20}")
_TRUNCATION_MARK = "\n…(truncated; full context is in the idea-foundry decision artifacts)"


class HumanDecisionTransportError(ValueError):
    def __init__(self, message, reason_code="transport-failed"):
        super().__init__(message)
        self.reason_code = reason_code


def _channel_id(entry):
    if isinstance(entry.get("discordChannelId"), str) and entry["discordChannelId"]:
        return entry["discordChannelId"]
    routing = entry.get("routing") if isinstance(entry.get("routing"), dict) else {}
    if isinstance(routing.get("discordChannelId"), str) and routing["discordChannelId"]:
        return routing["discordChannelId"]
    return None


def resolve_discord_decision_route(*, registry_path=None, repo_key=None, env=None):
    """Resolve the Discord channel for idea-foundry decisions with the kit routing rules."""
    env = os.environ if env is None else env
    registry_path = Path(registry_path or env.get("IDEA_FOUNDRY_FLEET_REGISTRY") or DEFAULT_FLEET_REGISTRY_PATH)
    repo_key = repo_key or env.get("IDEA_FOUNDRY_DISCORD_REPO_KEY") or DEFAULT_DISCORD_REPO_KEY
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HumanDecisionTransportError("Fleet registry is unreadable", reason_code="fleet-registry-invalid") from exc
    repositories = registry.get("repositories") if isinstance(registry, dict) else None
    if not isinstance(repositories, list):
        raise HumanDecisionTransportError("Fleet registry is malformed", reason_code="fleet-registry-invalid")
    matches = [item for item in repositories if isinstance(item, dict) and item.get("repoKey") == repo_key]
    if len(matches) != 1:
        reason = "duplicate-repoKey" if matches else "repo-not-found"
        raise HumanDecisionTransportError("Discord decision route is missing or ambiguous", reason_code=reason)
    entry = matches[0]
    if entry.get("state") != "ACTIVE":
        raise HumanDecisionTransportError("Discord decision route is not ACTIVE", reason_code="repo-not-active")
    channel_id = _channel_id(entry)
    if not channel_id:
        raise HumanDecisionTransportError("Discord decision route is unmapped", reason_code="discord-channel-unmapped")
    shared = [
        item
        for item in repositories
        if isinstance(item, dict)
        and item.get("repoKey") != repo_key
        and item.get("state") == "ACTIVE"
        and _channel_id(item) == channel_id
    ]
    if shared:
        raise HumanDecisionTransportError("Discord decision channel is shared", reason_code="discord-channel-shared")
    return {"repo_key": repo_key, "channel_id": channel_id, "repository": entry.get("identity")}


def bounded_discord_text(text, *, truncation_mark=_TRUNCATION_MARK):
    text = text or ""
    if len(text) <= DISCORD_MESSAGE_LIMIT:
        return text
    return text[: DISCORD_MESSAGE_LIMIT - len(truncation_mark)] + truncation_mark


def resolve_discord_component_ttl_ms(*, env=None, config=None):
    """Effective OpenClaw component TTL (`channels.discord.agentComponents.ttlMs`, max 24h)."""
    if config is None:
        env = os.environ if env is None else env
        path = env.get("OPENCLAW_CONFIG_PATH") or env.get("OPENCLAW_CONFIG") or str(Path.home() / ".openclaw" / "openclaw.json")
        try:
            config = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            config = {}
    channels = config.get("channels") if isinstance(config, dict) else None
    discord = channels.get("discord") if isinstance(channels, dict) else None
    components = discord.get("agentComponents") if isinstance(discord, dict) else None
    ttl_ms = components.get("ttlMs") if isinstance(components, dict) else None
    if isinstance(ttl_ms, bool) or not isinstance(ttl_ms, (int, float)) or ttl_ms <= 0:
        return DEFAULT_DISCORD_COMPONENT_TTL_MS
    return min(int(ttl_ms), MAX_DISCORD_COMPONENT_TTL_MS)


def decision_fingerprint(presentation):
    """Digest of the actionable callback values; stable across redeliveries of one decision."""
    values = []
    for block in (presentation or {}).get("blocks") or []:
        for button in (block or {}).get("buttons") or []:
            value = (button or {}).get("value")
            if isinstance(value, str) and value:
                values.append(value)
    return "sha256:" + hashlib.sha256("\n".join(sorted(values)).encode("utf-8")).hexdigest()


def _iso_ms(epoch_ms):
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_discord_send_response(raw, *, channel_id):
    """Parse the `openclaw message send --channel discord --json` reply.

    Canonical shape: top-level ``messageId`` equal to
    ``payload.result.receipt.primaryPlatformMessageId``, ``payload.deliveryStatus == "sent"``
    and every receipt part bound to the routed channel.
    """
    try:
        parsed = json.loads((raw or "").strip())
    except json.JSONDecodeError as exc:
        raise HumanDecisionTransportError("Discord send reply is not JSON", reason_code="discord-send-response-invalid") from exc
    payload = parsed.get("payload") if isinstance(parsed, dict) else None
    result = payload.get("result") if isinstance(payload, dict) else None
    receipt = result.get("receipt") if isinstance(result, dict) else None
    if (
        not isinstance(receipt, dict)
        or parsed.get("action") != "send"
        or parsed.get("channel") != "discord"
        or parsed.get("dryRun") is not False
        or payload.get("deliveryStatus") != "sent"
    ):
        raise HumanDecisionTransportError("Discord send reply is not a delivered send", reason_code="discord-send-response-invalid")
    message_id = parsed.get("messageId")
    if (
        not isinstance(message_id, str)
        or not _SNOWFLAKE_RE.fullmatch(message_id)
        or receipt.get("primaryPlatformMessageId") != message_id
    ):
        raise HumanDecisionTransportError("Discord send result lacks durable delivery identity", reason_code="discord-send-unbound")
    parts = receipt.get("parts") if isinstance(receipt.get("parts"), list) else []
    channels = {((part or {}).get("raw") or {}).get("channelId") for part in parts if isinstance(part, dict)}
    if channels != {channel_id}:
        raise HumanDecisionTransportError("Discord send reply is bound to another channel", reason_code="discord-send-channel-mismatch")
    sent_at = receipt.get("sentAt")
    if isinstance(sent_at, bool) or not isinstance(sent_at, int) or sent_at <= 0:
        raise HumanDecisionTransportError("Discord send reply lacks sentAt", reason_code="discord-send-response-invalid")
    return {"messageId": message_id, "channelId": channel_id, "sentAtMs": sent_at}


def discord_redelivery_reason(reference, *, now=None, margin_seconds=REDELIVER_MARGIN_SECONDS):
    """Why an active Discord delivery must be replaced by a fresh card, or None."""
    if not isinstance(reference, dict) or reference.get("provider") != "discord":
        return None
    try:
        expires_at = datetime.fromisoformat(str(reference.get("expiresAt")).replace("Z", "+00:00"))
    except ValueError:
        return "no-expiry-recorded"
    now = now or datetime.now(timezone.utc)
    if expires_at <= now:
        return "component-expired"
    if expires_at - timedelta(seconds=margin_seconds) <= now:
        return "component-expiring"
    return None


def send_discord_decision_prompt(
    prompt,
    *,
    authority,
    presentation=None,
    route=None,
    runner=subprocess.run,
    component_ttl_ms=None,
    decision_context=None,
    locale=DEFAULT_DISCORD_LOCALE,
):
    if actionable_transport(authority) != "discord":
        raise HumanDecisionTransportError("Discord is not the Human Decision authority", reason_code="not-authoritative")
    route = route or resolve_discord_decision_route()
    ttl_ms = component_ttl_ms or resolve_discord_component_ttl_ms()
    text, shown_presentation, shown_locale = present_discord_decision(
        prompt, presentation, context=decision_context, locale=locale
    )
    truncation_mark = DISCORD_TRUNCATION_MARK_JA if shown_locale == DEFAULT_DISCORD_LOCALE else _TRUNCATION_MARK
    argv = [
        "openclaw",
        "message",
        "send",
        "--channel",
        "discord",
        "--target",
        f"channel:{route['channel_id']}",
        "--message",
        bounded_discord_text(text, truncation_mark=truncation_mark),
        "--json",
    ]
    if shown_presentation is not None:
        argv.extend(["--presentation", json.dumps(shown_presentation, sort_keys=True, separators=(",", ":"))])
    result = runner(argv, shell=False, text=True, capture_output=True, timeout=30)
    if result.returncode != 0:
        raise HumanDecisionTransportError("Discord decision send failed", reason_code="discord-send-failed")
    sent = parse_discord_send_response(result.stdout, channel_id=route["channel_id"])
    return {
        "provider": "discord",
        "messageId": sent["messageId"],
        "channelId": sent["channelId"],
        "guildId": (authority.get("discord") or {}).get("guild_id"),
        "createdAt": _iso_ms(sent["sentAtMs"]),
        "expiresAt": _iso_ms(sent["sentAtMs"] + ttl_ms),
        "componentTtlMs": ttl_ms,
        "fingerprint": decision_fingerprint(presentation),
    }


def telegram_target_required(authority=None):
    """A Telegram target is required only while Telegram is the Human Decision authority."""
    authority = load_authority() if authority is None else authority
    return actionable_transport(authority) == "telegram"


def resolve_actionable_transport(authority=None):
    authority = load_authority() if authority is None else authority
    transport = actionable_transport(authority)
    if transport is None:
        raise HumanDecisionTransportError(
            "Human Decision authority is invalid; actionable card not sent",
            reason_code=authority.get("reason_code") or "authority-invalid",
        )
    return transport, authority
