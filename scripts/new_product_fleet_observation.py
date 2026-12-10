import argparse
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.common_handoff import PROTECTED_IMPLEMENTATION_POLICY_FIELDS, CommonHandoffValidationError, protected_policy_tokens_for_free_text, validate_common_handoff
from scripts.fleet_registry import FleetRegistryError, load_fleet_repositories
from scripts.github_issue_adapter import (
    ALLOWED_LIFECYCLE_MENTIONS,
    LIFECYCLE_LABELS,
    GitHubIssueAdapterError,
    draft_github_issue,
)


OBSERVATION_SOURCE = "koki-agent-kit fleet registry"
HUMAN_GATE = "WAITING_HUMAN_ISSUE_APPROVAL"
FOUNDATION_TITLE_SUFFIX = ": initial implementation foundation"


def _result(trial, *, advanced, disposition, reason=None, issue_draft=None):
    return {
        "advanced": advanced,
        "disposition": disposition,
        "reason": reason,
        "trial": trial,
        "issue_draft": issue_draft,
    }


def _blocked(trial, reason):
    return _result(copy.deepcopy(trial), advanced=False, disposition="BLOCKED", reason=reason)


def _wait(trial, reason):
    return _result(copy.deepcopy(trial), advanced=False, disposition="WAIT", reason=reason)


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


def _bootstrap_complete(trial):
    if _text(trial.get("intended_local_path")) == "":
        return False
    if trial.get("local_repository_scaffold") != "created":
        return False
    flags = trial.get("external_mutation_flags")
    if not isinstance(flags, dict):
        return False
    required = ("github_repository_created", "local_directory_created", "scaffold_written")
    if any(flags.get(key) is not True for key in required):
        return False
    attempt = trial.get("m7_3b_attempt")
    if isinstance(attempt, dict) and not _text(attempt.get("bootstrap_commit_sha")):
        return False
    return True


def _fleet_local_path(record):
    local = record.get("local")
    if not isinstance(local, dict):
        return ""
    return _text(local.get("path"))


def _policy_safe(text):
    if text in ALLOWED_LIFECYCLE_MENTIONS:
        return text
    safe = text
    for label in sorted(LIFECYCLE_LABELS, key=len, reverse=True):
        safe = safe.replace(label, "a lifecycle label")
    for field in protected_policy_tokens_for_free_text():
        safe = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(field)}(?![A-Za-z0-9_])", "[see source Common Handoff]", safe)
    return safe.strip()


def _unique_texts(items):
    unique = []
    for item in items:
        text = _policy_safe(item) if isinstance(item, str) else ""
        if text and text not in unique:
            unique.append(text)
    return unique


def build_initial_issue_foundation_handoff(handoff):
    return _foundation_handoff(handoff)


def _foundation_handoff(handoff):
    payload = validate_common_handoff(handoff)
    if payload.get("request_type") != "new-project":
        raise CommonHandoffValidationError("initial implementation intent is insufficient")
    title = payload["title"]
    drafted_title = title if title.endswith(FOUNDATION_TITLE_SUFFIX) else f"{title}{FOUNDATION_TITLE_SUFFIX}"
    if len(drafted_title) > 200:
        raise CommonHandoffValidationError("initial implementation intent is insufficient")
    product_id = payload["product_id"]
    work_item_id = payload["work_item_id"]
    objective = (
        f"Establish the smallest useful implementation foundation for {product_id} ({title}). "
        "Add the project and domain skeleton, core artifact and data contracts, fail-closed Hard Gate interfaces, "
        "external dependency adapter boundaries, audit and traceability foundations, and deterministic tests. "
        f"Keep every dependency recorded on Common Handoff {work_item_id} unverified. "
        "Do not implement live external integrations in this Issue."
    )
    acceptance_criteria = [
        "Project and domain skeleton exists for the handoff product and remains traceable to the source Common Handoff.",
        "Core artifact and data contracts are defined for the foundation slice.",
        "Fail-closed Hard Gate interfaces reject unknown or failed checks.",
        "External dependency adapter boundaries preserve each recorded dependency as unverified until a separate validation exists.",
        "Audit and traceability foundations connect candidate identity, Common Handoff, and implementation evidence.",
        "Deterministic tests cover the foundation contracts and fail-closed boundaries.",
    ]
    out_of_scope = _unique_texts(
        [
            "Live external integration, publishing, or metrics collection",
            "Treating an unverified external dependency as verified",
            "Creating this GitHub Issue without human approval",
            "Adding `agent:ready` requires explicit human confirmation.",
            *payload["out_of_scope"],
        ]
    )
    risks = _unique_texts(
        [
            "Unverified external dependencies must stay fail-closed at the adapter boundary until separately validated.",
            *payload["risks"],
        ]
    )
    dependencies = _unique_texts(payload["dependencies"])
    trace = dict(payload["traceability"])
    foundation = {
        "request_type": "new-project",
        "source_system": "idea-foundry",
        "work_item_id": work_item_id,
        "source_run": payload["source_run"],
        "title": drafted_title,
        "objective": objective,
        "acceptance_criteria": acceptance_criteria,
        "out_of_scope": out_of_scope,
        "risks": risks,
        "dependencies": dependencies,
        "traceability": trace,
        "product_id": product_id,
        "selected_idea_id": payload["selected_idea_id"],
        "implementation_phase": "initial implementation foundation",
    }
    repository_intent = _text(payload.get("repository_intent"))
    if repository_intent:
        foundation["repository_intent"] = repository_intent
    return validate_common_handoff(foundation)


def _handoff_matches_trial(trial, handoff, repository):
    if not isinstance(handoff, dict) or handoff.get("request_type") != "new-project":
        return "initial implementation intent is insufficient"
    try:
        payload = validate_common_handoff(handoff)
    except CommonHandoffValidationError:
        return "initial implementation intent is insufficient"
    candidate = _text(trial.get("source_candidate_identity"))
    trace = payload["traceability"]
    if trace.get("source_candidate_id") != candidate or payload.get("product_id") != candidate:
        return "candidate identity does not match bootstrap trial"
    if payload.get("work_item_id") != trial.get("common_handoff_work_item"):
        return "Common Handoff does not match bootstrap trial"
    repository_intent = _text(payload.get("repository_intent"))
    if repository_intent and repository_intent != repository:
        return "repository identity mismatch"
    return None


def _record_observation(trial, *, repository, local_path, observed_at, issue_draft, source_dependencies):
    updated = copy.deepcopy(trial)
    updated["current_state"] = "INITIAL_ISSUE_READY"
    updated["observed_fleet_status"] = "ACTIVE"
    updated["fleet_status"] = "ACTIVE"
    updated["fleet_discovery"] = "observed_active"
    updated["fleet_observation"] = {
        "observed_repository": repository,
        "observed_local_path": local_path,
        "observed_fleet_state": "ACTIVE",
        "observation_timestamp": observed_at,
        "observation_source": OBSERVATION_SOURCE,
    }
    updated["initial_issue_eligibility"] = {
        "eligible": False,
        "blocked_reason": "Human Issue approval is required before creating the initial implementation Issue.",
        "draft_prepared": True,
        "human_gate": HUMAN_GATE,
    }
    updated["initial_implementation_issue_eligible"] = False
    updated["initial_issue_identity"] = None
    updated["initial_issue_draft"] = {
        "status": "prepared",
        "human_gate": HUMAN_GATE,
        "title": issue_draft["title"],
        "work_item_id": issue_draft["work_item_id"],
        "labels": [],
        "mutation_performed": False,
        "source_dependencies": list(source_dependencies),
    }
    flags = dict(updated.get("external_mutation_flags") or {})
    flags["initial_issue_created"] = False
    flags["fleet_active_inferred"] = False
    updated["external_mutation_flags"] = flags
    safety = dict(updated.get("safety") or {})
    safety["fleet_state_altered"] = False
    safety["initial_issue_created"] = False
    updated["safety"] = safety
    if isinstance(updated.get("m7_3b_attempt"), dict):
        attempt = dict(updated["m7_3b_attempt"])
        attempt["fleet_discovery"] = "observed_active"
        attempt["initial_issue_created"] = False
        attempt["initial_issue_eligibility"] = False
        attempt["result"] = "INITIAL_ISSUE_READY"
        updated["m7_3b_attempt"] = attempt
    updated["blocker_reason"] = None
    return updated


def observe_new_product_fleet(trial, common_handoff, *, registry_path, observed_at, draft_issue=draft_github_issue):
    if not isinstance(trial, dict):
        return _blocked({}, "trial artifact is required")
    if trial.get("current_state") != "FLEET_DISCOVERY_PENDING":
        return _blocked(trial, "trial state must be FLEET_DISCOVERY_PENDING")

    repository, identity_error = _trial_repository(trial)
    if identity_error:
        return _blocked(trial, identity_error)
    if not _bootstrap_complete(trial):
        return _blocked(trial, "repository bootstrap completion evidence is insufficient")
    handoff_error = _handoff_matches_trial(trial, common_handoff, repository)
    if handoff_error:
        return _blocked(trial, handoff_error)

    try:
        repositories = load_fleet_repositories(registry_path)
    except FleetRegistryError as exc:
        return _blocked(trial, str(exc))

    local_path = _text(trial.get("intended_local_path"))
    identity_matches = [item for item in repositories if item.get("identity") == repository]
    if len(identity_matches) > 1:
        return _blocked(trial, "ambiguous Fleet repository identity")
    if not identity_matches:
        if any(_fleet_local_path(item) == local_path for item in repositories):
            return _blocked(trial, "repository identity mismatch")
        return _wait(trial, "Fleet repository not found")

    record = identity_matches[0]
    if _fleet_local_path(record) != local_path:
        return _blocked(trial, "local path mismatch")
    state = record.get("state")
    if state == "BLOCKED":
        return _blocked(trial, "Fleet state is BLOCKED")
    if state != "ACTIVE":
        return _wait(trial, f"Fleet state is {state}")

    try:
        foundation = _foundation_handoff(common_handoff)
        issue_draft = draft_issue(foundation)
    except (CommonHandoffValidationError, GitHubIssueAdapterError):
        return _blocked(trial, "initial implementation intent is insufficient")
    if not isinstance(issue_draft, dict) or issue_draft.get("labels") not in ([], None):
        return _blocked(trial, "initial implementation intent is insufficient")
    issue_draft = dict(issue_draft)
    issue_draft["labels"] = []
    source_dependencies = common_handoff.get("dependencies") if isinstance(common_handoff, dict) else []
    if not isinstance(source_dependencies, list):
        source_dependencies = []
    updated = _record_observation(
        trial,
        repository=repository,
        local_path=local_path,
        observed_at=observed_at,
        issue_draft=issue_draft,
        source_dependencies=source_dependencies,
    )
    return _result(updated, advanced=True, disposition="INITIAL_ISSUE_READY", issue_draft=issue_draft)


def _write_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Observe Fleet ACTIVE for a new-product bootstrap trial and prepare an Issue draft.")
    parser.add_argument("trial", help="Path to a bootstrap trial JSON artifact.")
    parser.add_argument("handoff", help="Path to the new-project Common Handoff JSON artifact.")
    parser.add_argument("--registry", required=True, help="Path to the canonical Fleet registry JSON. This command only reads it.")
    parser.add_argument("--trial-output", required=True, help="Write the updated trial JSON to this path.")
    parser.add_argument("--draft-output", help="Write the initial Issue draft JSON to this path when one is prepared.")
    parser.add_argument("--observed-at", required=True, help="Observation timestamp to record.")
    args = parser.parse_args(argv)

    trial = json.loads(Path(args.trial).read_text(encoding="utf-8"))
    handoff = json.loads(Path(args.handoff).read_text(encoding="utf-8"))
    result = observe_new_product_fleet(
        trial,
        handoff,
        registry_path=args.registry,
        observed_at=args.observed_at,
    )
    _write_json(args.trial_output, result["trial"])
    if result["issue_draft"] is not None and args.draft_output:
        _write_json(args.draft_output, result["issue_draft"])
    print(json.dumps({"advanced": result["advanced"], "disposition": result["disposition"], "reason": result["reason"]}, sort_keys=True))
    if result["disposition"] == "INITIAL_ISSUE_READY":
        return 0
    if result["disposition"] == "WAIT":
        return 2
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
