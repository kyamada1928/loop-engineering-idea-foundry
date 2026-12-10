"""Mark a deferred Issue Ready decision as scope-superseded.

The original decision stays in the decision log. A separate audit makes that
defer non-consumable for a later slice, and names the fresh decision id.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from scripts.production_v1_issue_ready import IssueReadyError
from scripts.production_v1_runner import ProductionV1Error, reopen_deferred_issue_ready
from scripts.runtime_state import atomic_write_json


SUPERSESSION_FILENAME = "production-v1-issue-ready-scope-supersessions.json"
SCOPE_SUPERSEDED_REASON = "scope-superseded"


def supersession_path(decision_log_path):
    return Path(decision_log_path).parent / SUPERSESSION_FILENAME


def reissued_issue_ready_decision_id(decision_id):
    if not isinstance(decision_id, str) or not decision_id:
        raise IssueReadyError("issue-ready decision id is missing")
    if decision_id.endswith("-S1"):
        raise IssueReadyError("issue-ready decision is already bound to S1")
    return f"{decision_id}-S1"


def _read_json_list(path):
    path = Path(path)
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise IssueReadyError("issue-ready scope supersession log must be a list")
    return payload


def load_scope_supersessions(decision_log_path):
    records = []
    for item in _read_json_list(supersession_path(decision_log_path)):
        if isinstance(item, dict) and item.get("decision_id"):
            records.append(item)
    return records


def load_superseded_issue_ready_message_ids(decision_log_path):
    message_ids = []
    for item in load_scope_supersessions(decision_log_path):
        message_id = item.get("original_message_id")
        if message_id and str(message_id) not in message_ids:
            message_ids.append(str(message_id))
    return message_ids


def supersede_deferred_issue_ready(
    *,
    state_dir,
    decision_log_path,
    decision_id,
    run,
    reason=SCOPE_SUPERSEDED_REASON,
    now=None,
):
    """Record that a deferred Issue Ready belongs to an older scope."""
    if not isinstance(run, dict) or run.get("state") != "BLOCKED":
        raise IssueReadyError("only a blocked issue-ready run can be scope-superseded")
    if run.get("block_reason") != "agent:ready confirmation deferred":
        raise IssueReadyError("only a deferred issue-ready block can be scope-superseded")
    if (run.get("human_decisions") or {}).get("agent_ready") != "deferred":
        raise IssueReadyError("deferred issue-ready consumption is missing")
    if (run.get("external_identities") or {}).get("github_issue_number"):
        raise IssueReadyError("issue-ready block cannot be superseded after a GitHub Issue exists")
    log = _read_json_list(decision_log_path)
    matches = [item for item in log if isinstance(item, dict) and item.get("decision_id") == decision_id]
    if len(matches) != 1:
        raise IssueReadyError("issue-ready decision to supersede is missing or ambiguous")
    recorded = matches[0]
    if recorded.get("result") != "deferred":
        raise IssueReadyError("only a deferred issue-ready decision can be scope-superseded")
    if recorded.get("source_run") != run.get("run_id"):
        raise IssueReadyError("issue-ready decision does not belong to this run")
    if now is None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    audit_path = Path(state_dir) / SUPERSESSION_FILENAME
    existing = _read_json_list(audit_path)
    for item in existing:
        if isinstance(item, dict) and item.get("decision_id") == decision_id:
            return item
    prompt_message = (recorded.get("provenance") or {}).get("prompt_message") or {}
    audit = {
        "schema_version": 1,
        "record_kind": "issue_ready_scope_supersession",
        "decision_id": decision_id,
        "reissued_decision_id": reissued_issue_ready_decision_id(decision_id),
        "reason": reason,
        "original_result": recorded.get("result"),
        "consumed_as_new_scope_approval": False,
        "agent_ready_authorized": False,
        "github_issue_create_authorized": False,
        "original_observed_at": recorded.get("observed_at"),
        "original_message_id": prompt_message.get("messageId"),
        "human_actor": recorded.get("human_actor") or {},
        "provenance": recorded.get("provenance") or {},
        "superseded_at": now,
    }
    existing.append(audit)
    atomic_write_json(audit_path, existing)
    return audit


def apply_scope_superseded_reopen(run, observations):
    """Return a run waiting on a fresh Issue Ready when the old defer was superseded."""
    if not isinstance(run, dict) or run.get("state") != "BLOCKED":
        return run
    if run.get("block_reason") != "agent:ready confirmation deferred":
        return run
    if (run.get("human_decisions") or {}).get("agent_ready") != "deferred":
        return run
    if (run.get("external_identities") or {}).get("github_issue_number"):
        return run
    superseded = {
        item for item in (observations.get("superseded_issue_ready_decision_ids") or []) if isinstance(item, str) and item
    }
    if not superseded:
        return run
    decisions = [
        item
        for item in (observations.get("issue_ready_decisions") or [])
        if isinstance(item, dict) and item.get("run_id") == run.get("run_id")
    ]
    live = [item for item in decisions if item.get("decision_id") not in superseded]
    deferred = [item for item in decisions if item.get("decision_id") in superseded and item.get("result") == "deferred"]
    audits = [
        item
        for item in (observations.get("issue_ready_scope_supersessions") or [])
        if isinstance(item, dict) and item.get("decision_id") in superseded and item.get("original_result") == "deferred"
    ]
    if live or len(deferred) != 1 or len(audits) != 1:
        return run
    if audits[0].get("decision_id") != deferred[0].get("decision_id"):
        return run
    new_decision_id = audits[0].get("reissued_decision_id")
    if not isinstance(new_decision_id, str) or not new_decision_id:
        return run
    try:
        return reopen_deferred_issue_ready(run, decision_id=new_decision_id)
    except ProductionV1Error as exc:
        raise IssueReadyError(str(exc)) from exc
