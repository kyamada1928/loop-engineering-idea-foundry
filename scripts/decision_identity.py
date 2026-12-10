"""Transport-safe canonical identities for decisions and acceptance criteria.

Display text (titles, criterion sentences, block reasons) is never an identity component,
except for the legacy ``ACn Label:`` prefix, which is already a short machine-safe label
and is kept so that recorded decision ids do not change.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata

from scripts.m8_telegram_live_trial import M8_DECISION_ID_MAX_BYTES, require_m8_callback_decision_id


SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
LEGACY_CRITERION_LABEL_RE = re.compile(r"^(AC\d+(?:[ _.-][A-Za-z0-9 _.-]*)?)\s*:")
MAX_CRITERION_KEY_LENGTH = 32
DIGEST_LENGTH = 16
LINEAGE_ID_DIGEST_LENGTH = 24


def canonical_digest(payload, length=DIGEST_LENGTH):
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def machine_token(value):
    """ASCII ``[A-Za-z0-9_.-]`` token, or None when nothing machine-safe survives."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip())
    text = re.sub(r"-{2,}", "-", text).strip("-._")
    return text or None


def build_lineage_machine_id(prefix, *components, canonical=None, max_length=120):
    """Build a deterministic ASCII identifier bounded by a downstream schema.

    Existing short, already-safe identifiers retain their exact spelling. When
    shortening is needed, the suffix hashes canonical lineage rather than any
    display text, keeping long IDs bounded and distinct across lineages.
    """
    normalized_prefix = machine_token(prefix)
    if not normalized_prefix:
        raise ValueError(f"lineage id prefix is not machine-safe: {prefix!r}")
    if not isinstance(max_length, int) or max_length < 1:
        raise ValueError("lineage id max_length must be a positive integer")
    raw = [str(item) for item in components if item is not None and str(item)]
    tokens = [machine_token(item) for item in raw]
    candidate = "-".join([normalized_prefix, *[token for token in tokens if token]])
    exact = normalized_prefix == prefix and all(token == item for token, item in zip(tokens, raw))
    if exact and len(candidate) <= max_length:
        return candidate

    digest = canonical_digest(canonical if canonical is not None else {"prefix": prefix, "components": raw}, LINEAGE_ID_DIGEST_LENGTH)
    room = max_length - len(digest) - 1
    if room < 1:
        raise ValueError("lineage id max_length is too small for a collision-resistant digest")
    head = candidate[:room].rstrip("-._")
    if not head:
        head = normalized_prefix[:room].rstrip("-._")
    if not head:
        raise ValueError("lineage id max_length is too small for the prefix")
    return f"{head}-{digest}"


def normalize_criterion_text(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


def criterion_text(item):
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        for key in ("text", "criterion"):
            if isinstance(item.get(key), str):
                return item[key].strip()
    return ""


def _explicit_key(item):
    if not isinstance(item, dict):
        return None
    for key in ("criterion_id", "id"):
        value = item.get(key)
        if isinstance(value, str) and SAFE_TOKEN_RE.fullmatch(value.strip()) and len(value.strip()) <= MAX_CRITERION_KEY_LENGTH:
            return value.strip()
    return None


def _legacy_label(text):
    match = LEGACY_CRITERION_LABEL_RE.match(text)
    if not match:
        return None
    label = match.group(1).strip()
    token = machine_token(label)
    if not token or len(token) > MAX_CRITERION_KEY_LENGTH:
        return None
    return label, token


def criteria_identities(items, *, handoff_id):
    """Canonical identity for every criterion of one handoff, in order.

    Priority: explicit safe ``criterion_id``; legacy ``ACn Label:`` prefix; otherwise
    ``C<ordinal>-<digest(handoff_id, ordinal, normalized text)>``.  A label or explicit id
    shared by several criteria of the same handoff is not unique, so those criteria fall back
    to the derived key.
    """
    entries = []
    for ordinal, item in enumerate(items):
        text = criterion_text(item)
        explicit = _explicit_key(item)
        legacy = None if explicit else _legacy_label(text)
        if explicit:
            entry = {"criterion_key": explicit, "label": explicit, "source": "explicit", "body": text}
        elif legacy:
            label, token = legacy
            entry = {"criterion_key": token, "label": label, "source": "label", "body": text.split(":", 1)[1].strip()}
        else:
            entry = {"criterion_key": None, "label": f"C{ordinal + 1}", "source": "derived", "body": text}
        entry.update({"ordinal": ordinal, "text": text})
        entries.append(entry)
    keys = [entry["criterion_key"] for entry in entries if entry["criterion_key"]]
    duplicated = {key for key in keys if keys.count(key) > 1}
    for entry in entries:
        if entry["criterion_key"] is None or entry["criterion_key"] in duplicated:
            digest = canonical_digest(
                {
                    "handoff_id": handoff_id,
                    "ordinal": entry["ordinal"],
                    "text": normalize_criterion_text(entry["text"]),
                },
                10,
            )
            entry.update({"criterion_key": f"C{entry['ordinal'] + 1}-{digest}", "label": f"C{entry['ordinal'] + 1}", "source": "derived"})
    return entries


def build_decision_id(prefix, *components, canonical=None, max_bytes=M8_DECISION_ID_MAX_BYTES):
    """Deterministic callback-safe decision id ``<prefix>-<components>``.

    Components are canonical machine values.  When they do not fit the transport budget, or
    are not machine-safe, the id keeps the safe head and appends a digest of the canonical
    input, so distinct inputs stay distinct.  The result always passes
    ``require_m8_callback_decision_id``.
    """
    if not isinstance(prefix, str) or not SAFE_TOKEN_RE.fullmatch(prefix):
        raise ValueError(f"decision id prefix is not machine-safe: {prefix!r}")
    raw = [str(item) for item in components]
    tokens = [machine_token(item) for item in raw]
    candidate = "-".join([prefix, *[token for token in tokens if token]])
    exact = all(token == item for token, item in zip(tokens, raw))
    if exact and len(candidate.encode("utf-8")) <= max_bytes:
        return require_m8_callback_decision_id(candidate)
    digest = canonical_digest(canonical if canonical is not None else {"prefix": prefix, "components": raw})
    room = max_bytes - len(digest) - 1
    head = candidate[:room].rstrip("-._")
    decision_id = f"{head}-{digest}" if head else f"{prefix}-{digest}"
    return require_m8_callback_decision_id(decision_id)
