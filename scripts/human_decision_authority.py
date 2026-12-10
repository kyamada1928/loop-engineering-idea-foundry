"""Human Decision authority transport shared with koki-agent-kit.

The single switch lives in the kit state root at ``human-decision/authority.json``
(owner-only).  A missing file keeps the legacy Telegram authority; a present but
invalid or ambiguous file resolves to no authority so neither transport may consume
or receive actionable decision cards.
"""

import json
import os
import re
import stat
from pathlib import Path


DEFAULT_KIT_STATE_ROOT = Path.home() / ".local" / "state" / "koki-agent-kit"
AUTHORITY_RELATIVE_PATH = Path("human-decision") / "authority.json"
TRANSPORTS = ("telegram", "discord")
_SNOWFLAKE = re.compile(r"^[1-9]\d{15,20}$")
_ALLOWED_KEYS = {"schemaVersion", "authorityTransport", "discord"}
_ALLOWED_DISCORD_KEYS = {"guildId", "allowedUserIds"}


def kit_state_root(explicit=None, env=None):
    env = os.environ if env is None else env
    if explicit:
        return Path(explicit)
    configured = env.get("IDEA_FOUNDRY_KIT_STATE_ROOT")
    if configured:
        return Path(configured)
    return DEFAULT_KIT_STATE_ROOT


def authority_path(state_root=None, env=None):
    return kit_state_root(state_root, env) / AUTHORITY_RELATIVE_PATH


def _invalid(reason_code):
    return {"ok": False, "authority_transport": None, "discord": None, "reason_code": reason_code, "source": "authority-file"}


def resolve_authority_document(document):
    if not isinstance(document, dict):
        return _invalid("human-decision-authority-invalid")
    if set(document) - _ALLOWED_KEYS:
        return _invalid("human-decision-authority-ambiguous")
    if document.get("schemaVersion") != 1:
        return _invalid("human-decision-authority-invalid")
    transport = document.get("authorityTransport")
    if transport not in TRANSPORTS:
        return _invalid("human-decision-authority-invalid")
    discord = None
    if "discord" in document:
        block = document["discord"]
        if not isinstance(block, dict) or set(block) - _ALLOWED_DISCORD_KEYS:
            return _invalid("discord-authority-config-invalid")
        guild_id = block.get("guildId")
        users = block.get("allowedUserIds")
        if not isinstance(guild_id, str) or not _SNOWFLAKE.match(guild_id):
            return _invalid("discord-guild-invalid")
        if not isinstance(users, list) or not users:
            return _invalid("discord-allowlist-invalid")
        if not all(isinstance(item, str) and _SNOWFLAKE.match(item) for item in users):
            return _invalid("discord-allowlist-invalid")
        discord = {"guild_id": guild_id, "allowed_user_ids": sorted(set(users))}
    if transport == "discord" and discord is None:
        return _invalid("discord-authority-config-missing")
    return {"ok": True, "authority_transport": transport, "discord": discord, "reason_code": None, "source": "authority-file"}


def load_authority(state_root=None, env=None):
    path = authority_path(state_root, env)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return {"ok": True, "authority_transport": "telegram", "discord": None, "reason_code": None, "source": "default"}
    except OSError:
        return _invalid("human-decision-authority-unreadable")
    if not stat.S_ISREG(info.st_mode):
        return _invalid("human-decision-authority-invalid")
    if info.st_mode & 0o077:
        return _invalid("human-decision-authority-permissions")
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _invalid("human-decision-authority-invalid")
    return resolve_authority_document(document)


def transport_may_consume(authority, transport):
    return bool(authority and authority.get("ok")) and authority.get("authority_transport") == transport


def actionable_transport(authority):
    """Transport that may receive actionable decision cards, or None when authority is invalid."""
    if not authority or not authority.get("ok"):
        return None
    return authority.get("authority_transport")
