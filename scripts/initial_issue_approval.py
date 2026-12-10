import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.fleet_registry import DEFAULT_FLEET_REGISTRY_PATH, FleetRegistryError, load_matching_fleet_repository
from scripts.github_issue_adapter import GitHubIssueAdapterError, create_github_issue, draft_github_issue
from scripts.m8_telegram_live_trial import build_m8_button_presentation
from scripts.new_product_fleet_observation import (
    HUMAN_GATE,
    build_initial_issue_foundation_handoff,
)
from scripts.product_decisions import ProductDecisionError, validate_decision
from scripts.telegram_product_decisions import render_decision_prompt


DECISION_TYPE = "initial_issue_approval"
DECISION_TYPE_LABEL = "Initial Issue Approval"
READY_STATE = "INITIAL_ISSUE_READY"
ISSUE_CREATED_STATE = "INITIAL_ISSUE_CREATED_PENDING_HUMAN_CONFIRMATION"
AGENT_READY_STATE = "AGENT_READY"
AGENT_READY_LABEL = "agent:ready"
EXECUTE_STATES = {READY_STATE, ISSUE_CREATED_STATE, AGENT_READY_STATE}
FINGERPRINT_FIELDS = (
    "title",
    "body",
    "work_item_id",
    "repository_intent",
    "source_candidate_id",
    "labels",
    "request_type",
)
SCOPE_LABELS = (
    ("Project and domain skeleton", "project/domain skeleton"),
    ("Core artifact and data contracts", "core artifact/data contracts"),
    ("Fail-closed Hard Gate", "fail-closed Hard Gates"),
    ("External dependency adapter", "external adapter boundaries"),
    ("Audit and traceability", "audit / traceability"),
    ("Deterministic tests", "deterministic tests"),
)
REJECT_NEXT_ACTION = (
    "Revise the initial issue draft and return to INITIAL_ISSUE_READY with a new draft fingerprint "
    "before requesting Telegram approval again."
)


class InitialIssueApprovalError(ValueError):
    def __init__(self, message, trial=None):
        super().__init__(message)
        self.trial = trial


def issue_draft_fingerprint(draft):
    payload = {key: copy.deepcopy(draft.get(key)) for key in FINGERPRINT_FIELDS}
    if payload.get("labels") is None:
        payload["labels"] = []
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _repository_full_name(identity):
    if not isinstance(identity, dict):
        return ""
    full_name = _text(identity.get("full_name"))
    if full_name:
        return full_name
    owner = _text(identity.get("owner"))
    name = _text(identity.get("name"))
    if owner and name:
        return f"{owner}/{name}"
    return ""


def _trial_repository(trial):
    names = []
    for key in ("github_repository_identity", "approved_repository_identity", "planned_repository_identity"):
        identity = trial.get(key)
        if identity in (None, {}):
            continue
        full_name = _repository_full_name(identity)
        if not full_name:
            return None, "repository identity is missing"
        names.append(full_name)
    if not names:
        return None, "repository identity is missing"
    if len(set(names)) != 1:
        return None, "repository identity mismatch"
    return names[0], None


def _creation_flag(trial):
    flags = trial.get("external_mutation_flags")
    safety = trial.get("safety")
    if not isinstance(flags, dict) or flags.get("initial_issue_created") is not False:
        return False
    if not isinstance(safety, dict) or safety.get("initial_issue_created") is not False:
        return False
    return True


def _scope_line(criterion):
    for prefix, label in SCOPE_LABELS:
        if isinstance(criterion, str) and criterion.startswith(prefix):
            return label
    text = criterion.strip() if isinstance(criterion, str) else ""
    if len(text) > 120:
        return text[:117].rstrip() + "..."
    return text


def _fleet_problem(trial, repository, registry_path):
    try:
        record = load_matching_fleet_repository(repository, registry_path=registry_path)
    except FleetRegistryError as exc:
        return str(exc)
    if record.get("state") != "ACTIVE":
        return "Fleet state is not ACTIVE"
    intended = _text(trial.get("intended_local_path"))
    local = record.get("local") if isinstance(record.get("local"), dict) else {}
    observed = _text(local.get("path"))
    if not intended or intended != observed:
        return "local path mismatch"
    return None


def _canonical_draft(handoff):
    try:
        foundation = build_initial_issue_foundation_handoff(handoff)
        return foundation, draft_github_issue(foundation)
    except (ProductDecisionError, GitHubIssueAdapterError, ValueError) as exc:
        raise InitialIssueApprovalError("canonical issue draft is invalid") from exc


def _draft_problem(trial, draft, handoff, repository):
    if not isinstance(draft, dict):
        return "canonical issue draft is missing"
    if draft.get("mutation_performed") is True or isinstance(draft.get("github_issue"), dict):
        return "canonical issue draft is invalid"
    if draft.get("request_type") != "new-project":
        return "canonical issue draft is invalid"
    if _text(draft.get("title")) == "" or _text(draft.get("body")) == "":
        return "canonical issue draft is invalid"
    if draft.get("repository_intent") != repository:
        return "repository identity mismatch"
    if draft.get("source_candidate_id") != trial.get("source_candidate_identity"):
        return "canonical issue draft is invalid"
    if draft.get("work_item_id") != trial.get("common_handoff_work_item"):
        return "canonical issue draft is invalid"
    if draft.get("labels") not in ([], None):
        return "canonical issue draft is invalid"
    try:
        _foundation, canonical = _canonical_draft(handoff)
    except InitialIssueApprovalError as exc:
        return str(exc)
    if issue_draft_fingerprint(draft) != issue_draft_fingerprint(canonical):
        return "draft fingerprint mismatch"
    if canonical.get("repository_intent") != repository:
        return "repository identity mismatch"
    if canonical.get("source_candidate_id") != trial.get("source_candidate_identity"):
        return "canonical issue draft is invalid"
    return None


def _request_problem(trial, draft, handoff, registry_path):
    if not isinstance(trial, dict):
        return "trial artifact is required"
    if trial.get("current_state") != READY_STATE:
        return "trial state must be INITIAL_ISSUE_READY"
    eligibility = trial.get("initial_issue_eligibility")
    if not isinstance(eligibility, dict) or eligibility.get("human_gate") != HUMAN_GATE:
        return "human gate must be WAITING_HUMAN_ISSUE_APPROVAL"
    if eligibility.get("draft_prepared") is not True:
        return "initial issue draft is not prepared"
    if not _creation_flag(trial):
        return "initial issue already created"
    if trial.get("initial_issue_identity") is not None:
        return "initial issue identity is already recorded"
    rejection = trial.get("initial_issue_rejection")
    repository, identity_error = _trial_repository(trial)
    if identity_error:
        return identity_error
    draft_error = _draft_problem(trial, draft, handoff, repository)
    if draft_error:
        return draft_error
    if isinstance(rejection, dict) and rejection.get("draft_fingerprint") == issue_draft_fingerprint(draft):
        return "initial issue draft was rejected"
    return _fleet_problem(trial, repository, registry_path)


def _approval_summary(product_name, draft, foundation, repository, candidate_id, fingerprint):
    scope = [_scope_line(item) for item in foundation.get("acceptance_criteria") or []]
    scope = [item for item in scope if item]
    unverified = 0
    for item in foundation.get("dependencies") or []:
        if isinstance(item, str) and "UNVERIFIED" in item:
            unverified += 1
    out_of_scope = foundation.get("out_of_scope") or []
    integrations = (
        "NOT included"
        if any(isinstance(item, str) and "Live external integration" in item for item in out_of_scope)
        else "see Issue draft"
    )
    lines = [
        product_name,
        "",
        "Initial implementation issue:",
        draft["title"],
        "",
        "Scope:",
    ]
    lines.extend(f"- {item}" for item in scope)
    lines.extend(
        [
            "",
            "External integrations:",
            integrations,
            "",
            "External dependencies:",
            f"{unverified} UNVERIFIED",
            "",
            "このIssueを実装しますか？",
            "",
            f"Candidate: {candidate_id}",
            f"Repository: {repository}",
            f"Draft fingerprint: {fingerprint}",
        ]
    )
    return lines, unverified


def _blocked(reason):
    return {
        "eligible": False,
        "reason": reason,
        "decision_type": DECISION_TYPE,
        "decision_type_label": DECISION_TYPE_LABEL,
        "send_status": "blocked",
        "actions": [],
    }


def prepare_initial_issue_approval(
    trial,
    draft,
    handoff,
    *,
    registry_path=DEFAULT_FLEET_REGISTRY_PATH,
    pending_requests=None,
    sender=None,
    observed_at="2026-09-23T00:00:00Z",
):
    if pending_requests is not None and not isinstance(pending_requests, list):
        raise InitialIssueApprovalError("pending request log must be a list")
    reason = _request_problem(trial, draft, handoff, registry_path)
    if reason:
        return _blocked(reason)

    repository, _identity_error = _trial_repository(trial)
    foundation, canonical = _canonical_draft(handoff)
    fingerprint = issue_draft_fingerprint(canonical)
    candidate_id = trial["source_candidate_identity"]
    work_item_id = canonical["work_item_id"]
    decision_id = f"DEC-IIA-{fingerprint[:32]}"
    product_name = _text(handoff.get("title")) or canonical["title"]
    summary, _unverified = _approval_summary(product_name, canonical, foundation, repository, candidate_id, fingerprint)
    owner, name = repository.split("/", 1)
    context = {
        "trial_id": trial.get("trial_id") or work_item_id,
        "decision_id": decision_id,
        "decision_type": DECISION_TYPE,
        "target": {
            "track": "initial-issue",
            "candidate_id": candidate_id,
            "repository": repository,
            "work_item_id": work_item_id,
            "draft_fingerprint": fingerprint,
            "lifecycle_state": READY_STATE,
        },
        "candidate": {"candidate_id": candidate_id},
        "repository": {"owner": owner, "name": name, "full_name": repository},
        "source_run": trial.get("trial_id") or canonical.get("source_run") or work_item_id,
        "work_item_id": work_item_id,
        "observed_at": observed_at,
        "approval_summary": summary,
    }
    prompt = render_decision_prompt(context)
    presentation = build_m8_button_presentation(context)
    actions = [button["value"].split(":")[2] for block in presentation["blocks"] for button in block["buttons"]]
    request = {
        "eligible": True,
        "reason": None,
        "decision_type": DECISION_TYPE,
        "decision_type_label": DECISION_TYPE_LABEL,
        "decision_id": decision_id,
        "candidate": candidate_id,
        "repository": repository,
        "issue_title": canonical["title"],
        "draft_fingerprint": fingerprint,
        "actions": actions,
        "button_labels": [button["label"] for block in presentation["blocks"] for button in block["buttons"]],
        "prompt": prompt,
        "presentation": presentation,
        "context": context,
    }
    if isinstance(pending_requests, list) and any(item.get("decision_id") == decision_id for item in pending_requests if isinstance(item, dict)):
        request["send_status"] = "replayed"
        return request
    if sender is None:
        request["send_status"] = "preview"
        return request
    sender(prompt, presentation)
    if isinstance(pending_requests, list):
        pending_requests.append({"decision_id": decision_id, "draft_fingerprint": fingerprint})
    request["send_status"] = "sent"
    return request


HUMAN_DECISION_TRANSPORTS = ("telegram", "discord")


def _telegram_authority(decision):
    provenance = decision.get("provenance") if isinstance(decision.get("provenance"), dict) else {}
    transport = provenance.get("transport")
    if transport not in HUMAN_DECISION_TRANSPORTS:
        raise InitialIssueApprovalError("Telegram or Discord decision artifact is required")
    callback = provenance.get("callback_action")
    classification = provenance.get("raw_response_classification")
    if callback not in {"approve", "reject"} and classification not in {"button_callback", "telegram_text"}:
        raise InitialIssueApprovalError("Telegram or Discord decision artifact is required")
    if provenance.get("implementation_authority_granted") is True:
        raise InitialIssueApprovalError("implementation write approval is outside this gate")
    actor = decision.get("human_actor") if isinstance(decision.get("human_actor"), dict) else {}
    if actor.get("kind") != f"{transport}_user":
        raise InitialIssueApprovalError("Telegram or Discord decision artifact is required")
    if decision.get("authorities", {}).get("implementation_write_approved") is not False:
        raise InitialIssueApprovalError("implementation write approval is outside this gate")
    if decision.get("authorities", {}).get("agent_ready_allowed") is not False:
        raise InitialIssueApprovalError("agent:ready is applied only after Issue creation")


def _matching_identity(identity, fingerprint):
    if not isinstance(identity, dict):
        return False
    return identity.get("draft_fingerprint") == fingerprint and isinstance(identity.get("number"), int) and identity.get("number") >= 1


def execute_initial_issue_decision(
    trial,
    draft,
    handoff,
    decision,
    *,
    registry_path=DEFAULT_FLEET_REGISTRY_PATH,
    create_issue=None,
    add_issue_label=None,
    explicit_live=False,
):
    if not explicit_live:
        raise InitialIssueApprovalError("live Issue creation requires explicit live invocation")
    try:
        decision = validate_decision(decision)
    except ProductDecisionError as exc:
        raise InitialIssueApprovalError(str(exc)) from exc
    if decision["decision_type"] != DECISION_TYPE:
        raise InitialIssueApprovalError("unknown decision type")
    _telegram_authority(decision)
    trial = copy.deepcopy(trial)
    repository, identity_error = _trial_repository(trial)
    if identity_error:
        raise InitialIssueApprovalError(identity_error, trial)
    try:
        foundation, canonical = _canonical_draft(handoff)
    except InitialIssueApprovalError as exc:
        raise InitialIssueApprovalError(str(exc), trial) from exc
    canonical_fingerprint = issue_draft_fingerprint(canonical)
    supplied_fingerprint = issue_draft_fingerprint(draft) if isinstance(draft, dict) else ""
    if supplied_fingerprint != canonical_fingerprint:
        raise InitialIssueApprovalError("draft fingerprint mismatch", trial)
    target = decision["target"]
    if target.get("draft_fingerprint") != canonical_fingerprint:
        raise InitialIssueApprovalError("stale draft approval", trial)
    if target.get("candidate_id") != trial.get("source_candidate_identity"):
        raise InitialIssueApprovalError("candidate identity mismatch", trial)
    if target.get("repository") != repository:
        raise InitialIssueApprovalError("repository identity mismatch", trial)
    if target.get("work_item_id") != canonical.get("work_item_id"):
        raise InitialIssueApprovalError("draft identity mismatch", trial)
    if target.get("lifecycle_state") != READY_STATE:
        raise InitialIssueApprovalError("stale draft approval", trial)
    if decision["result"] == "rejected":
        return _reject(trial, decision, canonical_fingerprint)
    if decision["authorities"].get("initial_issue_approved") is not True:
        raise InitialIssueApprovalError("Telegram approval is required", trial)
    fleet_problem = _fleet_problem(trial, repository, registry_path)
    if fleet_problem and trial.get("current_state") == READY_STATE and trial.get("initial_issue_identity") is None:
        raise InitialIssueApprovalError(fleet_problem, trial)
    if trial.get("current_state") not in EXECUTE_STATES:
        raise InitialIssueApprovalError("trial state must be INITIAL_ISSUE_READY", trial)
    rejection = trial.get("initial_issue_rejection")
    if isinstance(rejection, dict) and rejection.get("draft_fingerprint") == canonical_fingerprint:
        raise InitialIssueApprovalError("initial issue approval was rejected", trial)
    identity = trial.get("initial_issue_identity")
    if identity is not None and not _matching_identity(identity, canonical_fingerprint):
        raise InitialIssueApprovalError("initial issue identity is already recorded", trial)
    if trial.get("current_state") == AGENT_READY_STATE and _matching_identity(identity, canonical_fingerprint) and identity.get("agent_ready") is True:
        return {"trial": trial, "decision": decision, "issue": identity, "agent_ready": True, "status": "replayed"}
    if identity is None and create_issue is None:
        raise InitialIssueApprovalError("GitHub Issue creation requires an injected create_issue function", trial)
    if add_issue_label is None and not (isinstance(identity, dict) and identity.get("agent_ready") is True):
        raise InitialIssueApprovalError("agent:ready label requires an injected add_issue_label function", trial)

    recorded = trial.get("initial_issue_decision")
    if not isinstance(recorded, dict) or recorded.get("decision_id") != decision["decision_id"]:
        trial["initial_issue_decision"] = {
            "result": "approved",
            "decision_id": decision["decision_id"],
            "draft_fingerprint": canonical_fingerprint,
            "authority": "telegram",
            "candidate_id": target["candidate_id"],
            "repository": repository,
        }
    if identity is None:
        try:
            created = create_github_issue(
                foundation,
                dry_run=False,
                explicit_live=True,
                create_issue=lambda payload: create_issue({**payload, "repository": repository}),
            )
        except InitialIssueApprovalError:
            raise
        except Exception as exc:
            raise InitialIssueApprovalError("GitHub Issue creation failed after approval persisted", trial) from exc
        issue = created["github_issue"]
        trial["initial_issue_identity"] = {
            "number": issue["number"],
            "url": issue["url"],
            "repository": repository,
            "draft_fingerprint": canonical_fingerprint,
            "work_item_id": canonical["work_item_id"],
            "agent_ready": False,
        }
        flags = dict(trial.get("external_mutation_flags") or {})
        flags["initial_issue_created"] = True
        trial["external_mutation_flags"] = flags
        safety = dict(trial.get("safety") or {})
        safety["initial_issue_created"] = True
        trial["safety"] = safety
        trial["current_state"] = ISSUE_CREATED_STATE
        identity = trial["initial_issue_identity"]
    if identity.get("agent_ready") is not True:
        try:
            add_issue_label(repository, identity["number"], AGENT_READY_LABEL)
        except Exception as exc:
            raise InitialIssueApprovalError("agent:ready label failed after Issue creation", trial) from exc
        identity["agent_ready"] = True
        identity["labels"] = [AGENT_READY_LABEL]
        trial["current_state"] = AGENT_READY_STATE
    return {"trial": trial, "decision": decision, "issue": identity, "agent_ready": True, "status": "approved"}


def _reject(trial, decision, fingerprint):
    if trial.get("current_state") != READY_STATE or trial.get("initial_issue_identity") is not None:
        raise InitialIssueApprovalError("trial state must be INITIAL_ISSUE_READY", trial)
    if not _creation_flag(trial):
        raise InitialIssueApprovalError("initial issue already created", trial)
    existing = trial.get("initial_issue_rejection")
    if isinstance(existing, dict) and existing.get("decision_id") == decision["decision_id"] and existing.get("draft_fingerprint") == fingerprint:
        return {"trial": trial, "decision": decision, "issue": None, "agent_ready": False, "status": "replayed"}
    trial["initial_issue_rejection"] = {
        "result": "rejected",
        "decision_id": decision["decision_id"],
        "draft_fingerprint": fingerprint,
        "authority": "telegram",
        "next_action": REJECT_NEXT_ACTION,
    }
    trial["initial_issue_decision"] = {
        "result": "rejected",
        "decision_id": decision["decision_id"],
        "draft_fingerprint": fingerprint,
        "authority": "telegram",
    }
    return {"trial": trial, "decision": decision, "issue": None, "agent_ready": False, "status": "rejected"}


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Preview a Telegram Initial Issue Approval decision. This command does not send Telegram or create a GitHub Issue.")
    parser.add_argument("command", choices=["preview"])
    parser.add_argument("--trial", required=True)
    parser.add_argument("--draft", required=True)
    parser.add_argument("--handoff", required=True)
    parser.add_argument("--registry", default=str(DEFAULT_FLEET_REGISTRY_PATH))
    args = parser.parse_args(argv)
    preview = prepare_initial_issue_approval(
        _load_json(args.trial),
        _load_json(args.draft),
        _load_json(args.handoff),
        registry_path=args.registry,
        sender=None,
    )
    public = {
        "eligible": preview["eligible"],
        "reason": preview.get("reason"),
        "decision_type": preview["decision_type"],
        "decision_type_label": preview["decision_type_label"],
        "candidate": preview.get("candidate"),
        "repository": preview.get("repository"),
        "issue_title": preview.get("issue_title"),
        "actions": preview.get("actions") or [],
        "button_labels": preview.get("button_labels") or [],
        "send_status": preview.get("send_status"),
        "prompt": preview.get("prompt"),
    }
    print(json.dumps(public, indent=2, ensure_ascii=False, sort_keys=True))
    return 0 if preview["eligible"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
