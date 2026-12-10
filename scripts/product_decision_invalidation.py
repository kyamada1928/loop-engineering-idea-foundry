"""Invalidate a selected Human Decision that the run has not consumed.

The original decision record stays in the decision log. An invalidation audit
makes that selection terminal and non-consumable so a later decision can be
issued under a new id.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from scripts.product_decisions import ProductDecisionError
from scripts.runtime_state import atomic_write_json


INVALIDATION_FILENAME = "m8-product-decision-invalidations.json"
DISPUTED_UNCONSUMED_REASON = "human-disputed-unconsumed-selection"
_REISSUE_SUFFIX = re.compile(r"^(?P<body>.*)-R(?P<revision>[1-9][0-9]*)$")


def invalidation_path(decision_log_path):
    return Path(decision_log_path).parent / INVALIDATION_FILENAME


def reissued_decision_id(decision_id):
    match = _REISSUE_SUFFIX.fullmatch(decision_id or "")
    if not match:
        return f"{decision_id}-R2"
    return f"{match.group('body')}-R{int(match.group('revision')) + 1}"


def _read_json_list(path):
    path = Path(path)
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ProductDecisionError("invalidation log must be a list")
    return payload


def load_invalidated_decision_ids(decision_log_path):
    ids = []
    for item in _read_json_list(invalidation_path(decision_log_path)):
        if isinstance(item, dict) and item.get("decision_id") and item["decision_id"] not in ids:
            ids.append(item["decision_id"])
    return ids


def invalidate_unconsumed_selection(*, state_dir, decision_log_path, decision_id, run, reason=DISPUTED_UNCONSUMED_REASON, now=None):
    """Record that a technically valid, unconsumed selection must not grant authority."""
    if not isinstance(run, dict) or run.get("state") != "WAITING_PRODUCT_DECISION":
        raise ProductDecisionError("only an unconsumed waiting product decision can be invalidated")
    if (run.get("human_decisions") or {}).get("product"):
        raise ProductDecisionError("product decision was already consumed")
    if (run.get("external_identities") or {}).get("github_issue_number"):
        raise ProductDecisionError("product decision was already consumed")
    log = _read_json_list(decision_log_path)
    matches = [item for item in log if isinstance(item, dict) and item.get("decision_id") == decision_id]
    if len(matches) != 1:
        raise ProductDecisionError("decision to invalidate is missing or ambiguous")
    recorded = matches[0]
    if recorded.get("result") != "selected":
        raise ProductDecisionError("only a selected decision can be invalidated as disputed")
    if recorded.get("source_run") != run.get("run_id"):
        raise ProductDecisionError("decision does not belong to this run")
    if now is None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    audit_path = Path(state_dir) / INVALIDATION_FILENAME
    existing = _read_json_list(audit_path)
    for item in existing:
        if isinstance(item, dict) and item.get("decision_id") == decision_id:
            return item
    audit = {
        "schema_version": 1,
        "record_kind": "human_decision_invalidation",
        "decision_id": decision_id,
        "reason": reason,
        "original_interaction_technically_valid": True,
        "human_later_disputed_intent": True,
        "selection_consumed": False,
        "product_authority_granted": False,
        "original_result": recorded.get("result"),
        "original_content_hash": recorded.get("content_hash"),
        "original_observed_at": recorded.get("observed_at"),
        "human_actor": recorded.get("human_actor") or {},
        "provenance": recorded.get("provenance") or {},
        "invalidated_at": now,
    }
    existing.append(audit)
    atomic_write_json(audit_path, existing)
    return audit
