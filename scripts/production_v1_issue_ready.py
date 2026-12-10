import copy
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from scripts.m8_telegram_live_trial import send_prompt_via_openclaw
from scripts.openclaw_telegram_render import (
    BUTTON_DELIVERY,
    TELEGRAM_CALLBACK_DATA_MAX_BYTES,
    require_telegram_inline_keyboard,
)
from scripts.production_v1_runner import reconcile_waiting_agent_ready_gate
from scripts.runtime_state import RuntimeStateError, atomic_write_json, resolve_artifact_ref


ISSUE_CALLBACK_RE = re.compile(r"^pv1:issue:(ready|reject|duplicate|defer):([A-Za-z0-9_.-]{1,80})$")
DEFAULT_PENDING_CONTEXT = Path("docs/production-v1-current-pending-issue-ready-context.json")
DEFAULT_DECISION_LOG = Path("docs/production-v1-issue-ready-decisions-log.json")
DEFAULT_OUTPUT = Path("docs/production-v1-issue-ready-callback.json")
AGENT_READY_LABEL = "agent:ready"
AGENT_DONE_LABEL = "agent:done"
# Longest pv1 issue action used in callback_data.
PV1_ISSUE_CALLBACK_PREFIX = "pv1:issue:duplicate:"
PV1_ISSUE_RUN_ID_MAX_BYTES = TELEGRAM_CALLBACK_DATA_MAX_BYTES - len(PV1_ISSUE_CALLBACK_PREFIX.encode("utf-8"))


class IssueReadyError(ValueError):
    pass


class IssueReadyExecutionError(IssueReadyError):
    def __init__(self, message, partial_run):
        super().__init__(message)
        self.partial_run = partial_run


def require_pv1_issue_callback_run_id(run_id):
    if not isinstance(run_id, str) or not run_id:
        raise IssueReadyError("run_id is missing")
    for action in ("ready", "reject", "duplicate", "defer"):
        value = f"pv1:issue:{action}:{run_id}"
        if not ISSUE_CALLBACK_RE.fullmatch(value):
            raise IssueReadyError(f"run_id is not Telegram-callback-safe: {run_id!r}")
        if len(value.encode("utf-8")) > TELEGRAM_CALLBACK_DATA_MAX_BYTES:
            raise IssueReadyError(
                f"run_id exceeds Telegram callback_data budget ({TELEGRAM_CALLBACK_DATA_MAX_BYTES} bytes): {run_id!r}"
            )
    return run_id


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _atomic_json(path, payload):
    atomic_write_json(path, payload)


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _issue_ready_prompt_name(run):
    return f"production-v1-run-{require_pv1_issue_callback_run_id(run['run_id'])}-issue-ready-prompt.json"


def _run_display(run):
    suffix = str(run.get("run_id") or "").rsplit("-", 1)[-1]
    if suffix.isdigit():
        return f"#{suffix.zfill(3)[-3:]}"
    return str(run.get("run_id") or "")


def _proposal(run):
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    return context, proposal


def parse_pv1_issue_callback(callback_value):
    if not isinstance(callback_value, str) or not callback_value:
        raise IssueReadyError("malformed issue-ready callback")
    match = ISSUE_CALLBACK_RE.fullmatch(callback_value)
    if not match:
        raise IssueReadyError("malformed issue-ready callback")
    return {"namespace": "pv1:issue", "action": match.group(1), "run_id": match.group(2)}


def _proposal_lines(proposal, key):
    return [item.strip() for item in (proposal.get(key) or []) if isinstance(item, str) and item.strip()]


def issue_ready_decision_id_for(run):
    gate = run.get("issue_ready_gate") if isinstance(run.get("issue_ready_gate"), dict) else {}
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    explicit = gate.get("decision_id") or context.get("issue_ready_decision_id")
    if isinstance(explicit, str) and explicit:
        return explicit
    return f"DEC-PV1-ISSUE-READY-{run['run_id']}"


def issue_ready_prompt_text(run):
    context, proposal = _proposal(run)
    product = context.get("product") if isinstance(context.get("product"), dict) else {}
    product_name = product.get("name") or product.get("product_id") or "unknown"
    if proposal.get("slice"):
        slice_ref = proposal.get("slice")
        if isinstance(slice_ref, dict):
            slice_id = slice_ref.get("slice_id")
            slice_name = slice_ref.get("name")
            slice_title = " — ".join(str(value) for value in (slice_id, slice_name) if value)
        else:
            slice_title = str(slice_ref)
        program_title = proposal.get("program") or product_name
        acceptance = _proposal_lines(proposal, "acceptance_criteria") or ["unspecified"]
        excluded = _proposal_lines(proposal, "out_of_scope") or ["unspecified"]
        return "\n".join(
            [
                "Production V1 — Issue Review",
                "",
                f"Product: {product_name}",
                f"Program: {program_title}",
                f"Slice: {slice_title}",
                f"Run: {_run_display(run)}",
                "",
                "Issue title:",
                proposal.get("title") or "",
                "",
                "Scope:",
                proposal.get("objective") or proposal.get("proposed_change") or "",
                "",
                "Acceptance Criteria:",
                *[f"- {item}" for item in acceptance],
                "",
                "Out of Scope:",
                *[f"- {item}" for item in excluded],
            ]
        )
    problem = proposal.get("problem_opportunity") or proposal.get("title") or ""
    goal = proposal.get("proposed_change") or proposal.get("objective") or ""
    risks = _proposal_lines(proposal, "risks")
    risk = risks[0] if risks else "unspecified"
    scope = proposal.get("scope_estimate") or "unspecified"
    return "\n".join(
        [
            "Production V1 — Issue Review",
            "",
            f"Product: {product_name}",
            f"Run: {_run_display(run)}",
            "",
            "Proposal:",
            problem,
            "",
            "Goal:",
            goal,
            "",
            "Risk:",
            risk,
            "",
            "Scope:",
            str(scope),
        ]
    )


def build_issue_ready_presentation(run):
    run_id = require_pv1_issue_callback_run_id(run.get("run_id"))
    # One buttons block per action so OpenClaw 2026.7 emits one Telegram row
    # per button. Three controls in a single block collapse into one cramped row.
    return {
        "blocks": [
            {"type": "buttons", "buttons": [{"label": "Create Issue + Ready", "value": f"pv1:issue:ready:{run_id}", "style": "success"}]},
            {"type": "buttons", "buttons": [{"label": "Reject", "value": f"pv1:issue:reject:{run_id}", "style": "danger"}]},
            {"type": "buttons", "buttons": [{"label": "Duplicate", "value": f"pv1:issue:duplicate:{run_id}", "style": "secondary"}]},
            {"type": "buttons", "buttons": [{"label": "Defer", "value": f"pv1:issue:defer:{run_id}", "style": "secondary"}]},
        ]
    }


def build_issue_ready_pending_context(run):
    context, proposal = _proposal(run)
    product = context.get("product") if isinstance(context.get("product"), dict) else {}
    pending = {
        "schema_version": 1,
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "proposal_id": run.get("proposal_id") or proposal.get("proposal_id"),
        "repository": run["repository"],
        "product_id": run.get("product_id") or product.get("product_id"),
        "product_decision_id": context.get("decision_id"),
        "issue_ready_decision_id": issue_ready_decision_id_for(run),
        "artifact_refs": copy.deepcopy(run.get("artifact_refs") or {}),
        "callback_contract": {
            "ready": f"pv1:issue:ready:{run['run_id']}",
            "reject": f"pv1:issue:reject:{run['run_id']}",
            "duplicate": f"pv1:issue:duplicate:{run['run_id']}",
            "defer": f"pv1:issue:defer:{run['run_id']}",
        },
    }
    telegram = (run.get("issue_ready_gate") or {}).get("telegram")
    if isinstance(telegram, dict) and telegram.get("messageId"):
        pending["telegram"] = copy.deepcopy(telegram)
    gate = run.get("issue_ready_gate") if isinstance(run.get("issue_ready_gate"), dict) else {}
    superseded = gate.get("superseded_telegram")
    if isinstance(superseded, dict) and superseded.get("messageId"):
        pending["superseded_telegram"] = copy.deepcopy(superseded)
    if isinstance(telegram, dict) and telegram.get("messageId"):
        pending["accepted_message_ids"] = [str(telegram["messageId"])]
    return pending


def _load_pending_context(path):
    path = Path(path)
    if not path.exists():
        raise IssueReadyError("pending issue-ready context is required")
    context = _read_json(path)
    if not isinstance(context, dict):
        raise IssueReadyError("pending issue-ready context is required")
    required = ("run_id", "source_run", "work_item_id", "proposal_id", "repository")
    missing = [name for name in required if not context.get(name)]
    if missing:
        raise IssueReadyError(f"pending issue-ready context missing required fields: {', '.join(missing)}")
    return context


def _load_log(path):
    path = Path(path)
    if not path.exists():
        return []
    payload = _read_json(path)
    if not isinstance(payload, list):
        raise IssueReadyError("issue-ready decision log must contain a JSON array")
    return payload


def _canonical_decision(decision):
    comparable = {
        key: copy.deepcopy(decision[key])
        for key in sorted(decision)
        if key not in {"content_hash", "replay_of", "observed_at", "provenance"}
    }
    encoded = json.dumps(comparable, sort_keys=True, separators=(",", ":"))
    return encoded


def _result_for_action(action):
    return {"ready": "ready", "reject": "rejected", "duplicate": "duplicate", "defer": "deferred"}[action]


def _accepted_issue_ready_message_ids(context):
    superseded = set()
    superseded_telegram = context.get("superseded_telegram") if isinstance(context.get("superseded_telegram"), dict) else {}
    if superseded_telegram.get("messageId"):
        superseded.add(str(superseded_telegram["messageId"]))
    allowed = []
    telegram = context.get("telegram") if isinstance(context.get("telegram"), dict) else {}
    if telegram.get("messageId"):
        allowed.append(str(telegram["messageId"]))
    for item in context.get("accepted_message_ids") or []:
        if item is not None and str(item):
            allowed.append(str(item))
    return set(allowed) - superseded


def issue_ready_notification_needs_replacement(gate):
    if not isinstance(gate, dict):
        return False
    if gate.get("telegram_send_state") != "sent":
        return False
    if gate.get("replacement_send_state") == "sent":
        return False
    return gate.get("button_delivery") != BUTTON_DELIVERY


def ingest_issue_ready_callback(
    callback_value,
    *,
    pending_context_path=DEFAULT_PENDING_CONTEXT,
    decision_log_path=DEFAULT_DECISION_LOG,
    output_path=None,
    message_reference=None,
    human_actor=None,
    observed_at=None,
    state_dir=None,
):
    parsed = parse_pv1_issue_callback(callback_value)
    context = _load_pending_context(pending_context_path)
    if parsed["run_id"] != context.get("run_id") or parsed["run_id"] != context.get("source_run"):
        raise IssueReadyError("run identity mismatch")
    message_reference = message_reference or {"provider": "telegram"}
    transport = message_reference.get("provider") or "telegram"
    label = "Discord" if transport == "discord" else "Telegram"
    human_actor = human_actor or {"kind": f"{transport}_user", "id": "openclaw-callback"}
    bound = context.get("telegram") if isinstance(context.get("telegram"), dict) else {}
    if bound and (bound.get("provider") or "telegram") != transport:
        raise IssueReadyError(f"{label} callback does not match the recorded delivery transport")
    expected_message = bound.get("messageId")
    actual_message = message_reference.get("messageId") if isinstance(message_reference, dict) else None
    from scripts.issue_ready_scope_supersession import load_superseded_issue_ready_message_ids

    if actual_message and str(actual_message) in load_superseded_issue_ready_message_ids(decision_log_path):
        raise IssueReadyError("issue-ready callback targets a scope-superseded decision")
    allowed_messages = _accepted_issue_ready_message_ids(context)
    if allowed_messages and actual_message and str(actual_message) not in allowed_messages:
        raise IssueReadyError(f"{label} message identity mismatch")
    if expected_message and actual_message and not allowed_messages and expected_message != actual_message:
        raise IssueReadyError(f"{label} message identity mismatch")
    expected_sender = bound.get("sender_id") if transport == "telegram" else None
    actual_sender = human_actor.get("id") if isinstance(human_actor, dict) else None
    if expected_sender and actual_sender and expected_sender != actual_sender:
        raise IssueReadyError("Telegram sender identity mismatch")
    explicit_decision_id = context.get("issue_ready_decision_id")
    decision_id = explicit_decision_id if isinstance(explicit_decision_id, str) and explicit_decision_id else f"DEC-PV1-ISSUE-READY-{context['run_id']}"
    decision = {
        "schema_version": 1,
        "decision_id": decision_id,
        "decision_type": "agent_ready_confirmation",
        "run_id": context["run_id"],
        "source_run": context["source_run"],
        "work_item_id": context["work_item_id"],
        "proposal_id": context["proposal_id"],
        "repository": context["repository"],
        "product_decision_id": context.get("product_decision_id"),
        "result": _result_for_action(parsed["action"]),
        "callback_value": callback_value,
        "observed_at": observed_at or _now_iso(),
        "human_actor": copy.deepcopy(human_actor),
        "provenance": {
            "transport": transport,
            "prompt_message": copy.deepcopy(message_reference),
            "response_message": copy.deepcopy(message_reference),
            "callback_action": parsed["action"],
            "callback_contract": "pv1:issue",
            "raw_response_classification": "button_callback",
            "external_mutations": [f"{transport}_button_callback"],
            "implementation_authority_granted": False,
        },
        "authorities": {
            "github_issue_create_authorized": parsed["action"] == "ready",
            "agent_ready_authorized": parsed["action"] == "ready",
            "write_approval_granted": False,
            "merge_approval_granted": False,
        },
    }
    log = _load_log(decision_log_path)
    from scripts.issue_ready_scope_supersession import load_scope_supersessions

    superseded_ids = {item.get("decision_id") for item in load_scope_supersessions(decision_log_path)}
    fingerprint = _canonical_decision(decision)
    for item in log:
        if item.get("decision_id") in superseded_ids:
            continue
        if item.get("run_id") != decision["run_id"] or item.get("decision_type") != decision["decision_type"]:
            continue
        if _canonical_decision(item) == fingerprint:
            replay = copy.deepcopy(decision)
            replay["replay_of"] = item.get("decision_id")
            result = {"schema_version": 1, "append_status": "replayed", "decision": replay, "callback_value": callback_value}
            if output_path:
                _atomic_json(output_path, result)
            return result
        raise IssueReadyError("conflicting issue-ready decision")
    log.append(decision)
    _atomic_json(decision_log_path, log)
    if parsed["action"] == "duplicate" and state_dir is not None:
        from scripts.production_v1_continuous_loop import append_pre_implementation_review

        append_pre_implementation_review(
            state_dir,
            {
                "decision_id": context.get("product_decision_id"),
                "run_id": context["run_id"],
                "source_run": context["source_run"],
                "work_item_id": context["work_item_id"],
                "result": "duplicate",
                "product_result": "selected",
            },
        )
    result = {"schema_version": 1, "append_status": "appended", "decision": decision, "callback_value": callback_value}
    if output_path:
        _atomic_json(output_path, result)
    return result


def load_issue_ready_observations(decision_log_path=DEFAULT_DECISION_LOG):
    from scripts.issue_ready_scope_supersession import load_scope_supersessions

    try:
        log = _load_log(decision_log_path)
    except (json.JSONDecodeError, OSError, IssueReadyError):
        log = []
    decisions = [item for item in log if isinstance(item, dict) and item.get("run_id") and item.get("result")]
    try:
        audits = load_scope_supersessions(decision_log_path)
    except (json.JSONDecodeError, OSError, IssueReadyError):
        audits = []
    return {
        "issue_ready_decisions": decisions,
        "superseded_issue_ready_decision_ids": [item.get("decision_id") for item in audits if item.get("decision_id")],
        "issue_ready_scope_supersessions": audits,
    }


def _handoff_from_run(run, *, root, state_dir=None):
    refs = run.get("artifact_refs") or {}
    handoff_rel = refs.get("common_handoff")
    if not handoff_rel:
        raise IssueReadyError("canonical Common Handoff artifact is missing")
    try:
        return _read_json(resolve_artifact_ref(handoff_rel, root=root or ".", state_dir=state_dir))
    except (OSError, json.JSONDecodeError, RuntimeStateError) as exc:
        raise IssueReadyError("canonical Common Handoff artifact is unreadable") from exc


def _assert_approval_binding(run, approval):
    if not isinstance(approval, dict) or approval.get("result") != "ready":
        raise IssueReadyError("issue-ready approval is required")
    if approval.get("run_id") != run.get("run_id"):
        raise IssueReadyError("run identity mismatch")
    if approval.get("work_item_id") != run.get("work_item_id"):
        raise IssueReadyError("work item identity mismatch")
    if approval.get("proposal_id") != run.get("proposal_id"):
        raise IssueReadyError("proposal identity mismatch")
    if approval.get("repository") and approval.get("repository") != run.get("repository"):
        raise IssueReadyError("repository identity mismatch")


def _existing_issue(run, observed_issues):
    identities = run.get("external_identities") or {}
    number = identities.get("github_issue_number") or (run.get("issue_ready_gate") or {}).get("github_issue", {}).get("number")
    url = identities.get("github_issue_url") or (run.get("issue_ready_gate") or {}).get("github_issue", {}).get("url")
    if isinstance(number, int) and number >= 1:
        return {"number": number, "url": url or f"https://github.com/{run['repository']}/issues/{number}"}
    matches = []
    for issue in observed_issues or []:
        if not isinstance(issue, dict) or not isinstance(issue.get("number"), int):
            continue
        if issue.get("work_item_id") and issue.get("work_item_id") != run.get("work_item_id"):
            continue
        if issue.get("proposal_id") and issue.get("proposal_id") != run.get("proposal_id"):
            continue
        if issue.get("repository") and issue.get("repository") != run.get("repository"):
            continue
        matches.append(issue)
    if len(matches) > 1:
        raise IssueReadyError("ambiguous Issue observation for work item")
    if not matches:
        return None
    issue = matches[0]
    return {"number": issue["number"], "url": issue.get("url") or issue.get("html_url") or f"https://github.com/{run['repository']}/issues/{issue['number']}", "labels": list(issue.get("labels") or [])}


def _persist_issue_identity(run, issue):
    identities = run.setdefault("external_identities", {})
    identities["github_issue_number"] = issue["number"]
    if issue.get("url"):
        identities["github_issue_url"] = issue["url"]
    gate = run.setdefault("issue_ready_gate", {})
    gate["github_issue"] = {"number": issue["number"], "url": issue.get("url")}


def _issue_payload(run, issue):
    context, proposal = _proposal(run)
    return {
        "number": issue["number"],
        "url": issue.get("url"),
        "state": "OPEN",
        "labels": [AGENT_READY_LABEL],
        "work_item_id": run["work_item_id"],
        "proposal_id": run.get("proposal_id"),
        "repository": run["repository"],
        "title": proposal.get("title") or context.get("title"),
        "body": run["work_item_id"],
    }


def execute_authorized_issue_ready(
    run,
    approval,
    *,
    root=None,
    state_dir=None,
    create_issue=None,
    add_issue_label=None,
    observed_issues=None,
):
    run = copy.deepcopy(run)
    _assert_approval_binding(run, approval)
    gate = run.setdefault("issue_ready_gate", {})
    recorded = gate.get("approval")
    if recorded and recorded.get("result") not in {None, "ready"}:
        raise IssueReadyError("conflicting issue-ready decision")
    if not recorded:
        gate["approval"] = {
            "result": "ready",
            "run_id": approval["run_id"],
            "work_item_id": approval["work_item_id"],
            "proposal_id": approval["proposal_id"],
            "callback_value": approval.get("callback_value"),
            "persisted_at": _now_iso(),
        }
    existing = _existing_issue(run, observed_issues)
    if existing and AGENT_DONE_LABEL in set(existing.get("labels") or []):
        raise IssueReadyError(f"work item is already done in Issue #{existing['number']}; agent:ready is not re-applied")
    if not existing:
        if create_issue is None:
            raise IssueReadyError("GitHub Issue creation requires an injected create_issue function")
        try:
            handoff = _handoff_from_run(run, root=root, state_dir=state_dir)
            from scripts.github_issue_adapter import create_github_issue

            created = create_github_issue(
                handoff,
                dry_run=False,
                explicit_live=True,
                existing_issue=None,
                create_issue=create_issue,
            )
            existing = created["github_issue"]
        except IssueReadyExecutionError:
            raise
        except Exception as exc:
            raise IssueReadyExecutionError("GitHub Issue creation failed after approval persisted", run) from exc
    _persist_issue_identity(run, existing)
    labels = set(existing.get("labels") or [])
    already_labeled = gate.get("agent_ready_label_applied") is True or AGENT_READY_LABEL in labels
    if not already_labeled:
        if add_issue_label is None:
            raise IssueReadyExecutionError("agent:ready label requires an injected add_issue_label function", run)
        try:
            add_issue_label(run["repository"], existing["number"], AGENT_READY_LABEL)
        except IssueReadyExecutionError:
            raise
        except Exception as exc:
            raise IssueReadyExecutionError("agent:ready label failed after Issue creation", run) from exc
    gate["agent_ready_label_applied"] = True
    issue = _issue_payload(run, existing)
    return {
        "run": run,
        "github_issues": [issue],
        "write_approval_granted": False,
        "merge_approval_granted": False,
    }


def live_create_github_issue(draft, *, runner=subprocess.run):
    body = draft.get("body")
    title = draft.get("title")
    repository = draft.get("repository")
    if not isinstance(body, str) or not isinstance(title, str) or not isinstance(repository, str):
        raise IssueReadyError("canonical Issue draft is incomplete")
    handle, path = tempfile.mkstemp(prefix="pv1-issue-", suffix=".md")
    try:
        os.write(handle, body.encode("utf-8"))
        os.close(handle)
        result = runner(
            ["gh", "issue", "create", "--repo", repository, "--title", title, "--body-file", path],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if result.returncode != 0:
        raise IssueReadyError("GitHub Issue creation failed")
    url = (result.stdout or "").strip().splitlines()[-1] if (result.stdout or "").strip() else ""
    match = re.search(r"/issues/(\d+)\s*$", url)
    if not match:
        raise IssueReadyError("GitHub Issue creation did not return a valid Issue URL")
    return {"number": int(match.group(1)), "url": url}


def live_add_issue_label(repository, number, label=AGENT_READY_LABEL, *, runner=subprocess.run):
    result = runner(
        ["gh", "issue", "edit", str(number), "--repo", repository, "--add-label", label],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise IssueReadyError("agent:ready label mutation failed")
    return {"number": number, "label": label}


def issue_ready_notification_needs_transport_migration(gate, *, authority=None):
    """A sent Issue Review must be reissued when authority moved to another transport."""
    if not isinstance(gate, dict) or gate.get("telegram_send_state") != "sent":
        return False
    from scripts.human_decision_authority import actionable_transport, load_authority

    current = actionable_transport(load_authority() if authority is None else authority)
    delivered = gate.get("telegram") if isinstance(gate.get("telegram"), dict) else {}
    return current is not None and current != (delivered.get("provider") or "telegram")


def _issue_ready_decision_recorded(run, state_dir):
    ledger = Path(state_dir) / "production-v1-telegram-notification-ledger.json"
    if not ledger.exists():
        return False
    from scripts.production_v1_telegram_ledger import find_notifications

    decision_id = issue_ready_decision_id_for(run)
    return any(
        item.get("status") == "processed" and item.get("decision_id") == decision_id
        for item in find_notifications(ledger, gate="issue_ready", run_id=run["run_id"])
    )


def _enforce_single_active_issue_ready_card(run, state_dir, telegram):
    ledger = Path(state_dir) / "production-v1-telegram-notification-ledger.json"
    if (telegram or {}).get("provider") != "discord" or not ledger.exists():
        return
    from scripts.production_v1_telegram_ledger import supersede_discord_deliveries

    supersede_discord_deliveries(
        ledger,
        gate="issue_ready",
        run_id=run["run_id"],
        decision_id=issue_ready_decision_id_for(run),
        keep_message_id=telegram.get("messageId"),
    )


def maybe_send_issue_ready_prompt(run, *, root, state_dir, sender, authority=None, now=None):
    from scripts.human_decision_transport import decision_fingerprint, discord_redelivery_reason

    run = reconcile_waiting_agent_ready_gate(copy.deepcopy(run))
    if run.get("state") != "WAITING_AGENT_READY_CONFIRMATION":
        return {"run": run, "send_status": "not_waiting"}
    gate = run.setdefault("issue_ready_gate", {})
    replacing = False
    migrating = False
    redelivery_reason = None
    previous_telegram = None
    scope_reissue = gate.get("scope_reissue_pending") is True
    decision_id = issue_ready_decision_id_for(run)
    if scope_reissue:
        previous_telegram = copy.deepcopy(gate.get("telegram")) if isinstance(gate.get("telegram"), dict) else None
    elif gate.get("telegram_send_state") == "sent":
        migrating = issue_ready_notification_needs_transport_migration(gate, authority=authority)
        if not migrating:
            redelivery_reason = discord_redelivery_reason(gate.get("telegram"), now=now)
        if not migrating and not redelivery_reason and not issue_ready_notification_needs_replacement(gate):
            _enforce_single_active_issue_ready_card(run, state_dir, gate.get("telegram"))
            return {"run": run, "send_status": "already_sent"}
        if _issue_ready_decision_recorded(run, state_dir):
            return {"run": run, "send_status": "decision_recorded"}
        replacing = True
        previous_telegram = copy.deepcopy(gate.get("telegram")) if isinstance(gate.get("telegram"), dict) else None
    context = build_issue_ready_pending_context(run)
    presentation = build_issue_ready_presentation(run)
    recorded_fingerprint = (previous_telegram or {}).get("fingerprint")
    if redelivery_reason and recorded_fingerprint and recorded_fingerprint != decision_fingerprint(presentation):
        return {"run": run, "send_status": "blocked", "reason": "fingerprint-mismatch"}
    render_contract = require_telegram_inline_keyboard(presentation)
    text = issue_ready_prompt_text(run)
    if scope_reissue:
        text = (
            "Fresh Issue Ready for a new slice. "
            "The previous Issue Ready decision was deferred for a different scope and is not approval.\n\n"
            + text
        )
    elif migrating:
        text = "Replacement Issue Review — same run, same gate. Previous message was sent on a non-authoritative transport.\n\n" + text
    elif redelivery_reason:
        text = "Replacement Issue Review — same run, same gate. Previous card's buttons expired.\n\n" + text
    elif replacing:
        text = "Replacement Issue Review — same run, same gate. Previous message had no usable buttons.\n\n" + text
    prompt = {
        "schema_version": 1,
        "run_id": run["run_id"],
        "text": text,
        "presentation": presentation,
        "telegram_render_contract": render_contract,
        "telegram_send_state": "ready_after_persistence",
        "button_delivery": BUTTON_DELIVERY,
        "replaces_message_id": previous_telegram.get("messageId") if previous_telegram else None,
    }
    state_dir = Path(state_dir)
    pending_path = state_dir / "production-v1-current-pending-issue-ready-context.json"
    prompt_path = state_dir / _issue_ready_prompt_name(run)
    previous_context = None
    if redelivery_reason:
        try:
            previous_context = _read_json(pending_path)
        except (OSError, json.JSONDecodeError):
            previous_context = None
    if not redelivery_reason or not isinstance(previous_context, dict):
        _atomic_json(pending_path, context)
    _atomic_json(prompt_path, prompt)
    gate["telegram_send_state"] = "ready_after_persistence"
    try:
        reference = sender(prompt)
    except Exception as exc:
        gate["telegram_send_state"] = "failed_after_persistence"
        if replacing and previous_telegram:
            gate["telegram_send_state"] = "sent"
            gate["telegram"] = previous_telegram
        raise IssueReadyError("Telegram Issue Review send failed") from exc
    telegram = reference if isinstance(reference, dict) else {"provider": "telegram", "messageId": str(reference)}
    gate["telegram_send_state"] = "sent"
    gate["telegram"] = telegram
    gate["button_delivery"] = BUTTON_DELIVERY
    if replacing:
        gate["replacement_send_state"] = "sent"
        if previous_telegram:
            gate["superseded_telegram"] = previous_telegram
    if scope_reissue:
        gate["scope_reissue_pending"] = False
        if previous_telegram:
            gate["superseded_telegram"] = previous_telegram
    if telegram.get("messageId"):
        bound = {"provider": telegram.get("provider") or "telegram", "messageId": telegram["messageId"]}
        if telegram.get("sender_id"):
            bound["sender_id"] = telegram["sender_id"]
        if telegram.get("channelId"):
            bound["channelId"] = telegram["channelId"]
        context = {
            **context,
            "telegram": bound,
            "accepted_message_ids": [str(telegram["messageId"])],
            **({"superseded_telegram": previous_telegram} if previous_telegram else {}),
        }
        _atomic_json(pending_path, context)
    prompt["telegram_send_state"] = "sent"
    prompt["telegram"] = telegram
    _atomic_json(prompt_path, prompt)
    from scripts.production_v1_telegram_ledger import (
        find_notifications,
        mark_notification,
        record_telegram_notification,
        supersede_discord_deliveries,
    )

    ledger_path = state_dir / "production-v1-telegram-notification-ledger.json"
    superseded_reason = "replaced_transport_migration" if migrating else "replaced_buttonless_notification"
    if replacing and not redelivery_reason and previous_telegram and previous_telegram.get("messageId"):
        previous = find_notifications(
            ledger_path,
            gate="issue_ready",
            run_id=run["run_id"],
            message_id=str(previous_telegram["messageId"]),
        )
        if previous:
            mark_notification(ledger_path, previous[-1], status="superseded", terminal_reason=superseded_reason)
        else:
            record_telegram_notification(
                ledger_path,
                gate="issue_ready",
                run_id=run["run_id"],
                decision_id=decision_id,
                work_item_id=run.get("work_item_id"),
                proposal_id=run.get("proposal_id"),
                repository=run.get("repository"),
                telegram={
                    "message_id": str(previous_telegram["messageId"]),
                    "allowed_sender_id": previous_telegram.get("sender_id"),
                    "chat_id": previous_telegram.get("chat_id") or previous_telegram.get("sender_id"),
                },
                pending_context_path=str(pending_path),
                delivery_reference=previous_telegram,
            )
            recorded = find_notifications(
                ledger_path,
                gate="issue_ready",
                run_id=run["run_id"],
                message_id=str(previous_telegram["messageId"]),
            )
            if recorded:
                mark_notification(ledger_path, recorded[-1], status="superseded", terminal_reason=superseded_reason)
    record_telegram_notification(
        ledger_path,
        gate="issue_ready",
        run_id=run["run_id"],
        decision_id=decision_id,
        work_item_id=run.get("work_item_id"),
        proposal_id=run.get("proposal_id"),
        repository=run.get("repository"),
        telegram={
            "message_id": str(telegram["messageId"]) if telegram.get("messageId") is not None else None,
            "allowed_sender_id": telegram.get("sender_id"),
            "chat_id": telegram.get("chat_id") or telegram.get("sender_id"),
        },
        pending_context_path=str(pending_path),
        delivery_reference=telegram,
        prompt_path=prompt_path,
    )
    if telegram.get("provider") == "discord":
        supersede_discord_deliveries(
            ledger_path,
            gate="issue_ready",
            run_id=run["run_id"],
            decision_id=decision_id,
            keep_message_id=telegram.get("messageId"),
            replaced_message_id=(previous_telegram or {}).get("messageId") if redelivery_reason else None,
            now=now,
        )
    if redelivery_reason:
        gate["redelivery_reason"] = redelivery_reason
    return {
        "run": run,
        "send_status": "redelivered" if redelivery_reason else "replaced" if replacing else "sent",
        "telegram": telegram,
        "telegram_render_contract": render_contract,
    }


def build_issue_ready_sender(*, target=None, runner=subprocess.run):
    from scripts.human_decision_transport import telegram_target_required
    from scripts.m8_telegram_live_trial import resolve_telegram_target

    def _send(prompt):
        resolved = (target or resolve_telegram_target()) if telegram_target_required() else None
        reference = send_prompt_via_openclaw(
            prompt["text"],
            target=resolved,
            runner=runner,
            presentation=prompt.get("presentation"),
        )
        if isinstance(reference, dict):
            if reference.get("provider") == "discord":
                return dict(reference)
            return {**reference, "sender_id": resolved}
        return {"provider": "telegram", "messageId": str(reference), "sender_id": resolved}

    return _send
