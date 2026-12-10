import argparse
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from scripts.portfolio_feedback import build_m9_artifacts, write_m9_artifacts
from scripts.runtime_state import atomic_write_json


STATES = {
    "INITIALIZED",
    "PRODUCT_WORK_READY",
    "WAITING_PRODUCT_DECISION",
    "PRODUCT_SELECTED",
    "WAITING_PRODUCT_DEFINITION",
    "HANDOFF_READY",
    "WAITING_REPOSITORY_APPROVAL",
    "BOOTSTRAP_READY",
    "REPOSITORY_CREATED",
    "WAITING_FLEET_ACTIVE",
    "FLEET_ACTIVE",
    "ISSUE_DRAFT_READY",
    "WAITING_AGENT_READY_CONFIRMATION",
    "AGENT_READY",
    "AGENT_BLOCKED",
    "IMPLEMENTATION_RUNNING",
    "PR_READY",
    "WAITING_FINAL_MERGE",
    "MERGED",
    "AGENT_DONE",
    "FEEDBACK_INGESTED",
    "COMPLETE",
    "BLOCKED",
}

RUN_TYPES = {"new-project", "existing-project"}
TERMINAL_STATES = {"COMPLETE", "BLOCKED"}
# koki-agent-kit lifecycle labels that only exist after the kit claimed the Issue.
KIT_EXECUTION_LABELS = frozenset(
    {"agent:running", "agent:analyzed", "agent:write-approved", "agent:implementing", "agent:pr-open", "agent:done"}
)
KIT_STOPPED_LABELS = frozenset({"agent:blocked", "agent:failed"})


class ProductionV1Error(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _authority():
    return {
        "implementation_write_approved": False,
        "fleet_self_authorized": False,
        "agent_ready_auto_added": False,
        "github_issue_auto_created": False,
        "repository_auto_created": False,
        "auto_merge_allowed": False,
        "target_repository_write_allowed": False,
    }


def create_run(
    *,
    run_id,
    run_type,
    work_item_id,
    repository,
    candidate_id=None,
    proposal_id=None,
    product_id=None,
    product_definition_required=False,
    source_artifacts=None,
):
    if not run_id or not isinstance(run_id, str):
        raise ProductionV1Error("run_id is required")
    if run_type not in RUN_TYPES:
        raise ProductionV1Error("unknown run_type")
    if not work_item_id or not repository:
        raise ProductionV1Error("required product identity is missing")
    if run_type == "new-project" and not candidate_id:
        raise ProductionV1Error("new-project requires candidate_id")
    if run_type == "existing-project" and not proposal_id:
        raise ProductionV1Error("existing-project requires proposal_id")
    return {
        "schema_version": 1,
        "run_id": run_id,
        "run_type": run_type,
        "state": "INITIALIZED",
        "created_at": _now(),
        "updated_at": None,
        "work_item_id": work_item_id,
        "product_id": product_id,
        "candidate_id": candidate_id,
        "proposal_id": proposal_id,
        "repository": repository,
        "product_definition_required": bool(product_definition_required),
        "completed_transitions": [],
        "transitions": [],
        "pending_gate": None,
        "source_artifact_refs": list(source_artifacts or []),
        "external_identities": {"repository": repository},
        "human_decisions": {},
        "human_touchpoints": [],
        "touchpoints": [],
        "last_observed_external_state": {
            "fleet_status": None,
            "github_issue": None,
            "implementation_running": None,
            "write_approval": None,
            "pull_request": None,
            "agent_done": None,
        },
        "feedback": None,
        "block_reason": None,
        "authority": _authority(),
    }


def _validate_state(run):
    if not isinstance(run, dict) or run.get("schema_version") != 1 or run.get("state") not in STATES:
        raise ProductionV1Error("malformed production state")
    if run.get("run_type") not in RUN_TYPES or not run.get("run_id") or not run.get("work_item_id") or not run.get("repository"):
        raise ProductionV1Error("malformed production state")
    run.setdefault("completed_transitions", [])
    run.setdefault("transitions", [])
    run.setdefault("human_decisions", {})
    run.setdefault("human_touchpoints", [])
    run.setdefault("touchpoints", run["human_touchpoints"])
    run.setdefault("external_identities", {"repository": run.get("repository")})
    run.setdefault("last_observed_external_state", {})
    run.setdefault("authority", _authority())
    return run


def save_state(run, path):
    run = _validate_state(copy.deepcopy(run))
    path = Path(path)
    atomic_write_json(path, run)
    return path


def load_state(path):
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProductionV1Error("malformed production state") from exc
    return _validate_state(payload)


def _transition(run, state):
    if run["state"] == state:
        return False
    previous = run["state"]
    run["state"] = state
    event = {"from": previous, "to": state, "timestamp": _now()}
    run["transitions"].append(event)
    run["completed_transitions"].append(state)
    run["pending_gate"] = None
    run["updated_at"] = event["timestamp"]
    return True


def _block(run, reason):
    _transition(run, "BLOCKED")
    run["block_reason"] = reason
    return run


def reopen_deferred_issue_ready(run, *, decision_id):
    """Leave a deferred Issue Ready block for a fresh decision id.

    The previous defer stays in the decision log. This only clears the run's
    consumed defer so a new scope can ask for its own Issue Ready.
    """
    run = _validate_state(copy.deepcopy(run))
    if run["state"] != "BLOCKED" or run.get("block_reason") != "agent:ready confirmation deferred":
        raise ProductionV1Error("only a deferred issue-ready block can be reopened for a new scope")
    if run.get("human_decisions", {}).get("agent_ready") != "deferred":
        raise ProductionV1Error("deferred issue-ready consumption is missing")
    if (run.get("external_identities") or {}).get("github_issue_number"):
        raise ProductionV1Error("issue-ready block cannot be reopened after a GitHub Issue exists")
    if not isinstance(decision_id, str) or not decision_id or decision_id == f"DEC-PV1-ISSUE-READY-{run['run_id']}":
        raise ProductionV1Error("reopened issue-ready decision needs a fresh id")
    run["human_decisions"].pop("agent_ready", None)
    run["block_reason"] = None
    _transition(run, "WAITING_AGENT_READY_CONFIRMATION")
    gate = run.get("issue_ready_gate")
    if not isinstance(gate, dict):
        gate = {}
        run["issue_ready_gate"] = gate
    gate["decision_id"] = decision_id
    gate["scope_reissue_pending"] = True
    context = run.get("pending_decision_context")
    if isinstance(context, dict):
        context["issue_ready_decision_id"] = decision_id
    return run


def _set_gate(run, gate, required_action, *, interface, automatable, reason, authority_boundary):
    existing = run.get("pending_gate")
    payload = {
        "gate": gate,
        "required_action": required_action,
        "interface": interface,
        "authority_boundary": authority_boundary,
    }
    if existing and existing.get("gate") == gate:
        if (
            existing.get("interface") != interface
            or existing.get("required_action") != required_action
            or existing.get("authority_boundary") != authority_boundary
        ):
            run["pending_gate"] = payload
            for item in run["human_touchpoints"]:
                if item["gate"] == gate and item.get("decision") is None:
                    item["interface"] = interface
                    item["required_action"] = required_action
                    item["authority_boundary_involved"] = authority_boundary
        return
    run["pending_gate"] = payload
    _record_touchpoint(
        run,
        gate=gate,
        interface=interface,
        required_action=required_action,
        decision=None,
        theoretically_automatable=automatable,
        reason=reason,
        authority_boundary=authority_boundary,
    )


def reconcile_waiting_agent_ready_gate(run):
    if not isinstance(run, dict) or run.get("state") != "WAITING_AGENT_READY_CONFIRMATION":
        return run
    _set_gate(
        run,
        "agent_ready_confirmation",
        "Review Issue draft and explicitly authorize Issue creation + agent:ready",
        interface="Telegram inline button",
        automatable=True,
        reason="Current policy keeps the first formal implementation handoff explicit.",
        authority_boundary="Telegram Issue Ready + GitHub Issue + agent:ready",
    )
    return run


def _record_touchpoint(run, *, gate, interface, required_action, decision, theoretically_automatable, reason, authority_boundary):
    for item in run["human_touchpoints"]:
        if item["gate"] == gate:
            if decision and item.get("decision") is None:
                item["decision"] = decision
            return
    touchpoint = {
        "touchpoint_id": f"{run['run_id']}:tp:{len(run['human_touchpoints']) + 1}",
        "run_id": run["run_id"],
        "timestamp": _now(),
        "state": run["state"],
        "gate": gate,
        "interface": interface,
        "required_action": required_action,
        "decision": decision,
        "theoretically_automatable": theoretically_automatable,
        "why_human_approval_exists": reason,
        "authority_boundary_involved": authority_boundary,
    }
    run["human_touchpoints"].append(touchpoint)
    run["touchpoints"] = run["human_touchpoints"]


def _decision(run, decisions, name):
    if name in run["human_decisions"]:
        return run["human_decisions"][name]
    value = decisions.get(name)
    if value is None:
        return None
    allowed = {"duplicate"} if name == "pre_implementation_review" else {"selected", "approved", "provided", "rejected", "deferred"}
    if value not in allowed:
        raise ProductionV1Error(f"malformed decision for {name}")
    run["human_decisions"][name] = value
    for item in run["human_touchpoints"]:
        if item["gate"].startswith(name) or item["gate"] == _decision_gate_name(name):
            item["decision"] = value
    return value


def _decision_gate_name(name):
    return {
        "product": "product_selection",
        "product_definition": "product_definition",
        "repository_creation": "repository_creation_approval",
        "agent_ready": "agent_ready_confirmation",
        "pre_implementation_review": "pre_implementation_review",
        "final_merge": "final_merge_approval",
    }.get(name, name)


def _assert_pre_implementation_duplicate_allowed(run):
    if run["last_observed_external_state"].get("github_issue") or (run.get("external_identities") or {}).get("github_issue_number"):
        raise ProductionV1Error("pre-implementation duplicate is not allowed after GitHub Issue exists")
    if run["human_decisions"].get("agent_ready") == "approved" or run["state"] in {
        "AGENT_READY",
        "AGENT_BLOCKED",
        "IMPLEMENTATION_RUNNING",
        "PR_READY",
        "WAITING_FINAL_MERGE",
        "MERGED",
        "AGENT_DONE",
        "FEEDBACK_INGESTED",
        "COMPLETE",
    }:
        raise ProductionV1Error("pre-implementation duplicate is not allowed after agent:ready")
    if run["human_decisions"].get("product") != "selected":
        raise ProductionV1Error("pre-implementation duplicate requires a selected product decision")


def _record_out_of_band_github_merge(run, pr):
    recovery = run.setdefault("external_recovery", {})
    if recovery.get("final_merge"):
        return
    recovery["final_merge"] = {
        "kind": "out_of_band_github_merge",
        "pr_number": pr.get("number"),
        "merge_sha": pr.get("merge_sha"),
        "merged_at": pr.get("merged_at"),
        "telegram_merge_approval_observed": False,
    }
    _record_touchpoint(
        run,
        gate="out_of_band_github_merge",
        interface="GitHub manual action",
        required_action="Exact GitHub PR was merged out-of-band without Telegram merge approval",
        decision="externally_merged",
        theoretically_automatable=False,
        reason="A human merged the exact bound PR on GitHub; supervisor records the recovery without fabricating Telegram merge approval.",
        authority_boundary="out-of-band GitHub merge recovery",
    )


def _observe(run, observations):
    observed = run["last_observed_external_state"]
    if "fleet_status" in observations:
        observed["fleet_status"] = observations["fleet_status"]
    if "implementation_running" in observations:
        observed["implementation_running"] = bool(observations["implementation_running"])
    if "write_approval" in observations:
        observed["write_approval"] = observations["write_approval"]
        if observations["write_approval"] == "approved":
            _record_touchpoint(
                run,
                gate="koki_agent_kit_write_approval",
                interface="koki-agent-kit Telegram",
                required_action="Approve implementation write in koki-agent-kit",
                decision="approved",
                theoretically_automatable=False,
                reason="Implementation write approval remains owned by koki-agent-kit policy.",
                authority_boundary="koki-agent-kit implementation write approval",
            )
    if "github_issue" in observations:
        issue = observations["github_issue"]
        if not isinstance(issue, dict) or not issue.get("number"):
            raise ProductionV1Error("malformed issue observation")
        recorded = run["external_identities"].get("github_issue_number")
        if recorded and recorded != issue["number"]:
            raise ProductionV1Error("conflicting issue identity")
        run["external_identities"]["github_issue_number"] = issue["number"]
        observed["github_issue"] = copy.deepcopy(issue)
    if "pull_request" in observations:
        pr = observations["pull_request"]
        if not isinstance(pr, dict) or not pr.get("number"):
            raise ProductionV1Error("malformed PR observation")
        recorded = run["external_identities"].get("pull_request_number")
        if recorded and recorded != pr["number"]:
            raise ProductionV1Error("conflicting PR identity")
        run["external_identities"]["pull_request_number"] = pr["number"]
        if pr.get("merge_sha"):
            run["external_identities"]["merge_sha"] = pr["merge_sha"]
        observed["pull_request"] = copy.deepcopy(pr)
    if "agent_done" in observations:
        observed["agent_done"] = bool(observations["agent_done"])


def _observed_issue_labels(run):
    issue = run["last_observed_external_state"].get("github_issue")
    if not isinstance(issue, dict) or not isinstance(issue.get("labels"), list):
        return None
    return {label for label in issue["labels"] if isinstance(label, str)}


def _pull_request_open_or_merged(run):
    pr = run["last_observed_external_state"].get("pull_request") or {}
    return pr.get("state") in {"OPEN", "MERGED"}


def _kit_execution_observed(run):
    """Only kit-owned evidence counts; `agent:ready` alone is a handoff, not execution."""
    if _pull_request_open_or_merged(run):
        return True
    labels = _observed_issue_labels(run)
    if labels is not None:
        return bool(labels & KIT_EXECUTION_LABELS)
    return run["last_observed_external_state"].get("implementation_running") is True


def _kit_stopped_labels(run):
    return sorted((_observed_issue_labels(run) or set()) & KIT_STOPPED_LABELS)


def _issue_ref(run):
    number = (run.get("external_identities") or {}).get("github_issue_number")
    return f"Issue #{number}" if number else "the Issue"


def _set_kit_pickup_gate(run):
    run["pending_gate"] = {
        "gate": "agent_kit_pickup",
        "required_action": f"Wait for koki-agent-kit to claim {_issue_ref(run)}",
        "interface": "read-only external observation",
        "authority_boundary": "koki-agent-kit lifecycle",
    }


def _set_kit_recovery_gate(run, labels):
    run["pending_gate"] = {
        "gate": "agent_kit_recovery",
        "required_action": f"koki-agent-kit stopped {_issue_ref(run)} ({', '.join(labels)}); recover it through koki-agent-kit",
        "interface": "koki-agent-kit recovery",
        "authority_boundary": "koki-agent-kit lifecycle",
    }


def advance_run(run, *, observations=None, decisions=None, root=None):
    run = _validate_state(copy.deepcopy(run))
    observations = observations or {}
    decisions = decisions or {}
    _observe(run, observations)
    if "pre_implementation_review" in decisions:
        if decisions.get("pre_implementation_review") != "duplicate":
            raise ProductionV1Error("malformed decision for pre_implementation_review")
        if run["state"] not in {
            "PRODUCT_SELECTED",
            "HANDOFF_READY",
            "WAITING_FLEET_ACTIVE",
            "FLEET_ACTIVE",
            "ISSUE_DRAFT_READY",
            "WAITING_AGENT_READY_CONFIRMATION",
        }:
            _assert_pre_implementation_duplicate_allowed(run)
    progressed = True
    while progressed and run["state"] not in TERMINAL_STATES:
        progressed = False
        state = run["state"]
        if state == "INITIALIZED":
            progressed = _transition(run, "PRODUCT_WORK_READY")
        elif state == "PRODUCT_WORK_READY":
            progressed = _transition(run, "WAITING_PRODUCT_DECISION")
        elif state == "WAITING_PRODUCT_DECISION":
            _set_gate(
                run,
                "product_selection",
                "Select or reject the product candidate/improvement",
                interface="Telegram inline button",
                automatable=False,
                reason="Product choice is the primary human product decision.",
                authority_boundary="idea-foundry product decision",
            )
            product = _decision(run, decisions, "product")
            if product == "rejected":
                _block(run, "product decision rejected")
                progressed = True
            elif product == "deferred":
                _block(run, "product decision deferred")
                progressed = True
            elif product == "selected":
                progressed = _transition(run, "PRODUCT_SELECTED")
        elif state == "PRODUCT_SELECTED":
            if run["run_type"] == "new-project" and run.get("product_definition_required") and _decision(run, decisions, "product_definition") != "provided":
                progressed = _transition(run, "WAITING_PRODUCT_DEFINITION")
            else:
                progressed = _transition(run, "HANDOFF_READY")
        elif state == "WAITING_PRODUCT_DEFINITION":
            _set_gate(
                run,
                "product_definition",
                "Provide missing source-backed product definition",
                interface="operator record",
                automatable=False,
                reason="Historical discovery evidence can lack implementation-ready product definition.",
                authority_boundary="idea-foundry product definition",
            )
            if _decision(run, decisions, "product_definition") == "provided":
                progressed = _transition(run, "HANDOFF_READY")
        elif state == "HANDOFF_READY":
            if run["run_type"] == "new-project":
                progressed = _transition(run, "WAITING_REPOSITORY_APPROVAL")
            else:
                progressed = _transition(run, "WAITING_FLEET_ACTIVE")
        elif state == "WAITING_REPOSITORY_APPROVAL":
            _set_gate(
                run,
                "repository_creation_approval",
                f"Approve or reject creation of {run['repository']}",
                interface="Telegram inline button",
                automatable=False,
                reason="Repository creation is an external mutation and must identify the repository.",
                authority_boundary="idea-foundry repository creation approval",
            )
            repo_decision = _decision(run, decisions, "repository_creation")
            if repo_decision == "rejected":
                _block(run, "repository creation rejected")
                progressed = True
            elif repo_decision == "approved":
                progressed = _transition(run, "BOOTSTRAP_READY")
        elif state == "BOOTSTRAP_READY":
            progressed = _transition(run, "REPOSITORY_CREATED")
        elif state == "REPOSITORY_CREATED":
            progressed = _transition(run, "WAITING_FLEET_ACTIVE")
        elif state == "WAITING_FLEET_ACTIVE":
            if run["last_observed_external_state"].get("fleet_status") == "ACTIVE":
                progressed = _transition(run, "FLEET_ACTIVE")
            else:
                run["pending_gate"] = {
                    "gate": "fleet_active",
                    "required_action": "Wait for koki-agent-kit Fleet ACTIVE",
                    "interface": "read-only external observation",
                    "authority_boundary": "koki-agent-kit Fleet authorization",
                }
        elif state == "FLEET_ACTIVE":
            progressed = _transition(run, "ISSUE_DRAFT_READY")
        elif state == "ISSUE_DRAFT_READY":
            progressed = _transition(run, "WAITING_AGENT_READY_CONFIRMATION")
        elif state == "WAITING_AGENT_READY_CONFIRMATION":
            _set_gate(
                run,
                "agent_ready_confirmation",
                "Review Issue draft and explicitly authorize Issue creation + agent:ready",
                interface="Telegram inline button",
                automatable=True,
                reason="Current policy keeps the first formal implementation handoff explicit.",
                authority_boundary="Telegram Issue Ready + GitHub Issue + agent:ready",
            )
            review = _decision(run, decisions, "pre_implementation_review")
            agent_ready = _decision(run, decisions, "agent_ready")
            if review == "duplicate":
                if agent_ready == "approved":
                    raise ProductionV1Error("pre-implementation duplicate conflicts with agent:ready approval")
                _assert_pre_implementation_duplicate_allowed(run)
                _record_touchpoint(
                    run,
                    gate="pre_implementation_review",
                    interface="operator record",
                    required_action="Stop a selected candidate that is duplicate or stale before Issue creation",
                    decision="duplicate",
                    theoretically_automatable=False,
                    reason="Product approval can precede later completed-run consumption; pre-implementation review can still refuse a stale candidate.",
                    authority_boundary="idea-foundry pre-implementation review",
                )
                _block(run, "pre-implementation review: duplicate/stale candidate")
                progressed = True
            elif agent_ready == "rejected":
                _block(run, "agent:ready confirmation rejected")
                progressed = True
            elif agent_ready == "deferred":
                _block(run, "agent:ready confirmation deferred")
                progressed = True
            elif agent_ready == "approved":
                progressed = _transition(run, "AGENT_READY")
        elif state == "AGENT_READY":
            stopped = _kit_stopped_labels(run)
            if stopped:
                progressed = _transition(run, "AGENT_BLOCKED")
                _set_kit_recovery_gate(run, stopped)
            elif _kit_execution_observed(run):
                progressed = _transition(run, "IMPLEMENTATION_RUNNING")
            else:
                _set_kit_pickup_gate(run)
        elif state == "AGENT_BLOCKED":
            stopped = _kit_stopped_labels(run)
            if stopped:
                _set_kit_recovery_gate(run, stopped)
            else:
                progressed = _transition(run, "AGENT_READY")
        elif state == "IMPLEMENTATION_RUNNING":
            if _pull_request_open_or_merged(run):
                progressed = _transition(run, "PR_READY")
            else:
                stopped = _kit_stopped_labels(run)
                if stopped:
                    progressed = _transition(run, "AGENT_BLOCKED")
                    _set_kit_recovery_gate(run, stopped)
        elif state == "PR_READY":
            progressed = _transition(run, "WAITING_FINAL_MERGE")
        elif state == "WAITING_FINAL_MERGE":
            _set_gate(
                run,
                "final_merge_approval",
                "Review the implementation PR and explicitly authorize merge",
                interface="Telegram inline button",
                automatable=False,
                reason="Final merge changes the protected product history.",
                authority_boundary="koki-agent-kit Telegram merge approval",
            )
            merge_decision = _decision(run, decisions, "final_merge")
            pr = run["last_observed_external_state"].get("pull_request") or {}
            if merge_decision == "rejected":
                _block(run, "final merge rejected")
                progressed = True
            elif merge_decision == "approved" and pr.get("state") == "MERGED":
                progressed = _transition(run, "MERGED")
            elif merge_decision is None and pr.get("state") == "MERGED":
                _record_out_of_band_github_merge(run, pr)
                progressed = _transition(run, "MERGED")
        elif state == "MERGED":
            if run["last_observed_external_state"].get("agent_done") is True:
                progressed = _transition(run, "AGENT_DONE")
        elif state == "AGENT_DONE":
            run["feedback"] = _feedback_summary(root)
            progressed = _transition(run, "FEEDBACK_INGESTED")
        elif state == "FEEDBACK_INGESTED":
            progressed = _transition(run, "COMPLETE")
    run["updated_at"] = run.get("updated_at") or _now()
    return run


def _feedback_summary(root):
    if root is None:
        return {"m9_feedback_connected": True, "mode": "deferred_or_injected"}
    artifacts = build_m9_artifacts(Path(root))
    write_m9_artifacts(Path(root), artifacts)
    return {
        "m9_feedback_connected": True,
        "mode": "local_replay",
        "normalized_outcome_count": len(artifacts["outcomes"]),
        "portfolio_product_count": len(artifacts["knowledge"]["products"]),
    }


def touchpoint_metrics(run):
    run = _validate_state(copy.deepcopy(run))
    touchpoints = run.get("human_touchpoints") or []
    return {
        "total_human_touchpoints": len(touchpoints),
        "telegram_button_clicks": sum(1 for item in touchpoints if item["interface"] == "Telegram inline button" and item.get("decision")),
        "github_manual_actions": sum(1 for item in touchpoints if item["interface"] == "GitHub manual action"),
        "terminal_commands_requiring_human_execution": sum(1 for item in touchpoints if item["interface"] == "terminal"),
        "manual_copy_paste_operations": sum(1 for item in touchpoints if item["interface"] == "manual copy/paste"),
        "exceptional_interventions": sum(1 for item in touchpoints if item.get("gate", "").startswith("exception")),
        "normal_path_approvals": sum(1 for item in touchpoints if item.get("decision") in {"selected", "approved", "provided"}),
    }


def approval_reduction_analysis():
    return {
        "candidate_or_improvement_selection": {
            "classification": "MUST_REMAIN_HUMAN",
            "evidence_needed_to_reduce": "A separate product policy that can safely rank business/user value without hiding the product decision.",
        },
        "repository_creation_approval": {
            "classification": "NEEDS_MORE_EVIDENCE",
            "evidence_needed_to_reduce": "Repeated clean new-project runs with exact repository identity, collision checks, and rollback-free bootstrap evidence.",
        },
        "agent_ready_confirmation": {
            "classification": "SAFE_TO_CONSOLIDATE",
            "evidence_needed_to_reduce": "A policy tying explicit product handoff confirmation to a reviewed Issue draft without auto-adding the label prematurely.",
        },
        "koki_agent_kit_write_approval": {
            "classification": "NEEDS_MORE_EVIDENCE",
            "evidence_needed_to_reduce": "Implementation-risk stratification and koki-agent-kit policy support for low-risk write approval consolidation.",
        },
        "final_merge_approval": {
            "classification": "MUST_REMAIN_HUMAN",
            "evidence_needed_to_reduce": "Not targeted for removal in Production V1; merge remains the final protected-history approval.",
        },
    }


def historical_replay(root, lineage):
    root = Path(root)
    if lineage == "bookshelf-evo-001":
        evidence = json.loads((root / "docs/m5-e2e-trial-bookshelf-evo-001.json").read_text(encoding="utf-8"))
        common = evidence["common_handoff"]
        trace = evidence["traceability"]
        run = create_run(
            run_id="production-v1-replay-bookshelf-evo-001",
            run_type="existing-project",
            work_item_id=common["work_item_id"],
            repository=common["repository"],
            product_id=common.get("product_id"),
            proposal_id=common["proposal_id"],
            source_artifacts=["docs/m5-e2e-trial-bookshelf-evo-001.json"],
        )
        return advance_run(
            run,
            root=root,
            decisions={"product": "selected", "agent_ready": "approved", "final_merge": "approved"},
            observations={
                "fleet_status": "ACTIVE",
                "github_issue": {"number": trace["github_issue"]["number"], "state": trace["github_issue"].get("state")},
                "implementation_running": True,
                "write_approval": "approved",
                "pull_request": {
                    "number": trace["implementation_pr"]["number"],
                    "state": trace["implementation_pr"]["state"],
                    "merge_sha": trace["implementation_pr"].get("merge_sha"),
                },
                "agent_done": bool(trace["terminal_agent_done"]["observed"]),
            },
        )
    if lineage == "return-deadline-theater":
        evidence = json.loads((root / "docs/m7-final-closeout-return-deadline-theater.json").read_text(encoding="utf-8"))
        run = create_run(
            run_id="production-v1-replay-return-deadline-theater",
            run_type="new-project",
            work_item_id="M7-3A3-IDEA-2026-003-COMMON-HANDOFF",
            repository=evidence["repository"],
            product_id=evidence["product_id"],
            candidate_id=evidence["product_id"],
            product_definition_required=True,
            source_artifacts=["docs/m7-final-closeout-return-deadline-theater.json"],
        )
        return advance_run(
            run,
            root=root,
            decisions={"product": "selected", "product_definition": "provided", "repository_creation": "approved", "agent_ready": "approved", "final_merge": "approved"},
            observations={
                "fleet_status": "ACTIVE",
                "github_issue": {"number": evidence["initial_issue"]["number"], "state": evidence["initial_issue"].get("state")},
                "implementation_running": True,
                "write_approval": "approved",
                "pull_request": {
                    "number": evidence["implementation_pr"]["number"],
                    "state": evidence["implementation_pr"]["state"],
                    "merge_sha": evidence["implementation_pr"].get("merged_commit"),
                },
                "agent_done": evidence["initial_issue"].get("terminal_label") == "agent:done",
            },
        )
    raise ProductionV1Error("unknown historical replay lineage")


def _status_text(run):
    gate = run.get("pending_gate")
    if run["state"] == "COMPLETE":
        return "Production V1 run is COMPLETE."
    if run["state"] == "BLOCKED":
        return f"Production V1 run is BLOCKED: {run.get('block_reason')}"
    if gate:
        return f"Run {run['run_id']} is waiting at {run['state']}: {gate['required_action']}."
    return f"Run {run['run_id']} is at {run['state']}."


def main(argv=None):
    parser = argparse.ArgumentParser(description="Production V1 controlled operation runner")
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start")
    start.add_argument("--run-id", required=True)
    start.add_argument("--run-type", required=True, choices=sorted(RUN_TYPES))
    start.add_argument("--work-item-id", required=True)
    start.add_argument("--repository", required=True)
    start.add_argument("--candidate-id")
    start.add_argument("--proposal-id")
    start.add_argument("--product-id")
    start.add_argument("--product-definition-required", action="store_true")
    start.add_argument("--state-file", required=True)
    resume = sub.add_parser("resume")
    resume.add_argument("--state-file", required=True)
    status = sub.add_parser("status")
    status.add_argument("--state-file", required=True)
    args = parser.parse_args(argv)
    if args.command == "start":
        run = create_run(
            run_id=args.run_id,
            run_type=args.run_type,
            work_item_id=args.work_item_id,
            repository=args.repository,
            candidate_id=args.candidate_id,
            proposal_id=args.proposal_id,
            product_id=args.product_id,
            product_definition_required=args.product_definition_required,
        )
        run = advance_run(run)
        save_state(run, args.state_file)
    elif args.command == "resume":
        run = advance_run(load_state(args.state_file))
        save_state(run, args.state_file)
    else:
        run = load_state(args.state_file)
    print(_status_text(run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
