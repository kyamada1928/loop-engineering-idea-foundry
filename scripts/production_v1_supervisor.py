import argparse
import copy
import json
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common_handoff import bounded_handoff_objective, validate_common_handoff
from scripts.existing_project_product_goal import ensure_existing_project_proposal_objective
from scripts.fleet_registry import DEFAULT_FLEET_REGISTRY_PATH, FleetRegistryError, load_matching_fleet_repository
from scripts.github_issue_adapter import create_github_issue
from scripts.human_decision_reissue import reconcile_pending_product_decisions
from scripts.human_decision_transport import telegram_target_required
from scripts.m8_telegram_live_trial import resolve_telegram_target, send_m8_button_prompt_via_openclaw, send_prompt_via_openclaw
from scripts.production_v1_runner import TERMINAL_STATES, ProductionV1Error, _block, advance_run, historical_replay, load_state, reconcile_waiting_agent_ready_gate, save_state
from scripts.m8_callback_ingress import DEFAULT_DECISION_LOG, load_product_decision_observations
from scripts.opportunity_replenishment import default_bookshelf_product_repository
from scripts.production_v1_continuous_loop import continuous_loop_once, maintain_pending_decision_delivery
from scripts.production_v1_offpath_recovery import offpath_recovery_once
from scripts.production_v1_issue_ready import (
    DEFAULT_DECISION_LOG as DEFAULT_ISSUE_READY_LOG,
    IssueReadyError,
    build_issue_ready_sender,
    execute_authorized_issue_ready,
    live_add_issue_label,
    live_create_github_issue,
    load_issue_ready_observations,
    maybe_send_issue_ready_prompt,
)
from scripts.runtime_state import (
    RuntimeStateError,
    atomic_write_json,
    prepare_runtime_state,
    resolve_artifact_ref,
    resolve_state_dir,
    resolve_state_file,
    run_artifact_refs,
    write_state_artifact,
)


DEFAULT_STATE_DIR = Path("docs")
DEFAULT_PID_FILE = Path("/tmp/idea-foundry-production-v1-supervisor.pid")
DEFAULT_INTERVAL_SECONDS = 60
EARLIER_RUN_INSTANCE_DECISIONS = "earlier_run_instance_decisions"
DEFAULT_AGENT_KIT_STATE_ROOT = Path.home() / ".local/state/koki-agent-kit"
DEFAULT_LAUNCH_AGENT_PLIST = Path("ops/launchagents/com.koki.idea-foundry.production-v1-supervisor.plist")
LAUNCH_AGENT_LABEL = "com.koki.idea-foundry.production-v1-supervisor"
DEFAULT_GH_PATHS = ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "gh")
MONOTONIC_AGENT_READY_LABELS = {
    "agent:ready",
    "agent:analyzed",
    "agent:write-approved",
    "write-approved",
    "agent:implementation-running",
    "implementation-running",
    "agent:pr-open",
    "agent:done",
}
EXPECTED_ISSUE_TITLES = {
    "PV1-003-BOOKSHELF-EVO-007": "Improve BookShelf: random_key-based public shelf retrieval",
}
GITHUB_ISSUE_REFRESH_STATES = {
    "WAITING_AGENT_READY_CONFIRMATION",
    "AGENT_READY",
    "AGENT_BLOCKED",
    "IMPLEMENTATION_RUNNING",
    "PR_READY",
    "WAITING_FINAL_MERGE",
    "MERGED",
    "AGENT_DONE",
    "FEEDBACK_INGESTED",
}
AGENT_DONE_LABEL = "agent:done"


class SupervisorError(ValueError):
    pass


def _json_files(root):
    root = Path(root)
    if not root.exists():
        return []
    return sorted(root.glob("**/*.json"))


def _load_run_candidate(path):
    try:
        return load_state(path)
    except ProductionV1Error:
        return None


def discover_active_runs(root):
    active = []
    for path in _json_files(root):
        run = _load_run_candidate(path)
        if not run or run["state"] in TERMINAL_STATES:
            continue
        active.append({"run_id": run["run_id"], "state": run["state"], "path": str(path)})
    active.sort(key=lambda item: (item["run_id"], item["path"]))
    return active


def active_run_report(root, *, run_id=None):
    active = discover_active_runs(root)
    if run_id:
        matches = [item for item in active if item["run_id"] == run_id]
        if not matches:
            return {"status": "no_active_run", "active_runs": active}
        if len(matches) > 1:
            raise SupervisorError(f"multiple active state files for run_id {run_id}")
        return {"status": "active", "run": matches[0], "active_runs": active}
    if not active:
        return {"status": "no_active_run", "active_runs": []}
    if len(active) == 1:
        return {"status": "active", "run": active[0], "active_runs": active}
    # Concurrent product runs are valid; caller supervises each entry in active_runs.
    return {"status": "multiple_active", "active_runs": active}


def _atomic_json(path, payload):
    atomic_write_json(path, payload)


def _strings(value):
    return [item.strip() for item in value or [] if isinstance(item, str) and item.strip()]


def _required_text(name, value):
    if not isinstance(value, str) or not value.strip():
        raise SupervisorError(f"required artifact preparation failed: missing {name}")
    return value.strip()


def _existing_project_common_handoff_from_run(run, *, root):
    ensured = ensure_existing_project_proposal_objective(run, root=root)
    ensured_context = ensured.get("pending_decision_context") if isinstance(ensured.get("pending_decision_context"), dict) else {}
    ensured_proposal = ensured_context.get("proposal") if isinstance(ensured_context.get("proposal"), dict) else {}
    context = run.setdefault("pending_decision_context", {})
    proposal = context.setdefault("proposal", {})
    if isinstance(proposal, dict):
        if not (isinstance(proposal.get("objective"), str) and proposal.get("objective").strip()):
            if isinstance(ensured_proposal.get("objective"), str) and ensured_proposal["objective"].strip():
                proposal["objective"] = ensured_proposal["objective"]
        for key in ("risks", "dependencies"):
            current = [item for item in proposal.get(key) or [] if isinstance(item, str) and item.strip()]
            ensured_values = ensured_proposal.get(key) if isinstance(ensured_proposal.get(key), list) else []
            if not current and ensured_values:
                proposal[key] = list(ensured_values)
    refs = list(run.get("source_artifact_refs") or [])
    for ref in ensured.get("source_artifact_refs") or []:
        if ref not in refs:
            refs.append(ref)
    run["source_artifact_refs"] = refs
    context = run.get("pending_decision_context") or {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    repository = context.get("repository") if isinstance(context.get("repository"), dict) else {}
    source_artifacts = list(run.get("source_artifact_refs") or [])
    acceptance = [item for item in _strings(proposal.get("acceptance_criteria")) if item]
    if not acceptance:
        acceptance = [
            _required_text("proposal objective", proposal.get("objective") or proposal.get("proposed_change")),
            "The repository trusted verification command from koki-agent-kit configuration passes.",
            "No credentials, API keys, or local-only secrets are introduced.",
        ]
    out_of_scope = [
        "Do not change koki-agent-kit policy, Fleet authorization, merge rules, or protected repository paths.",
        "Do not add lifecycle labels or start implementation from idea-foundry.",
        "Do not treat UNVERIFIED_EXTERNAL_DEPENDENCY entries as verified.",
    ]
    for item in _strings(proposal.get("out_of_scope")):
        if item not in out_of_scope:
            out_of_scope.append(item)
    common = {
        "request_type": "existing-project",
        "source_system": "idea-foundry",
        "work_item_id": run["work_item_id"],
        "source_run": run["run_id"],
        "title": _required_text("proposal title", proposal.get("title")),
        "objective": bounded_handoff_objective(proposal),
        "acceptance_criteria": acceptance,
        "out_of_scope": out_of_scope,
        "risks": _strings(proposal.get("risks")),
        "dependencies": _strings(proposal.get("dependencies")),
        "traceability": {
            "source_system": "idea-foundry",
            "source_run": run["run_id"],
            "work_item_id": run["work_item_id"],
            "request_type": "existing-project",
            "proposal_id": run["proposal_id"],
            "repository": run["repository"],
            "source_artifacts": source_artifacts,
        },
        "product_id": run.get("product_id") or (context.get("product") or {}).get("product_id"),
        "repository": repository.get("full_name") or run["repository"],
        "proposal_id": run["proposal_id"],
    }
    return validate_common_handoff(common)


def _artifact_text(root, ref, state_dir):
    return resolve_artifact_ref(ref, root=root, state_dir=state_dir).read_text(encoding="utf-8")


def _artifact_refs_valid(root, refs, state_dir=None):
    try:
        handoff = json.loads(_artifact_text(root, refs["common_handoff"], state_dir))
        validate_common_handoff(handoff)
        draft = json.loads(_artifact_text(root, refs["issue_draft"], state_dir))
        expected = create_github_issue(handoff, dry_run=True)
        preview = _artifact_text(root, refs["issue_preview"], state_dir)
    except (KeyError, OSError, json.JSONDecodeError, ValueError, RuntimeStateError):
        return False
    return draft == expected and preview == expected["body"]


def _write_artifact(root, ref, text, state_dir):
    write_state_artifact(resolve_artifact_ref(ref, root=root, state_dir=state_dir), text, state_dir=state_dir)


def _prepare_issue_artifacts(run, *, root, state_dir=None):
    root = Path(root or ".")
    refs = run_artifact_refs(run)
    previous = run.get("artifact_refs") if isinstance(run.get("artifact_refs"), dict) else {}
    superseded = {ref for ref in previous.values() if isinstance(ref, str) and ref not in refs.values()}
    source_refs = [ref for ref in run.get("source_artifact_refs") or [] if ref not in superseded]
    for rel in refs.values():
        if rel not in source_refs:
            source_refs.append(rel)
    run["source_artifact_refs"] = source_refs
    try:
        if run["run_type"] != "existing-project":
            raise SupervisorError("required artifact preparation failed: unsupported run type")
        handoff = _existing_project_common_handoff_from_run(run, root=root)
        draft = create_github_issue(handoff, dry_run=True)
    except Exception as exc:
        if isinstance(exc, SupervisorError):
            raise
        raise SupervisorError(f"required artifact preparation failed: {exc}") from exc
    if previous == refs and _artifact_refs_valid(root, refs, state_dir):
        if json.loads(_artifact_text(root, refs["common_handoff"], state_dir)) == handoff:
            return run
    _write_artifact(root, refs["common_handoff"], json.dumps(handoff, indent=2, sort_keys=True) + "\n", state_dir)
    _write_artifact(root, refs["issue_draft"], json.dumps(draft, indent=2, sort_keys=True) + "\n", state_dir)
    _write_artifact(root, refs["issue_preview"], draft["body"], state_dir)
    if not _artifact_refs_valid(root, refs, state_dir):
        raise SupervisorError("required artifact preparation failed: artifact validation failed")
    run["artifact_refs"] = refs
    return run


def build_product_prompt_transaction(run, *, run_path, pending_context_path, prompt_path, decision_id, target):
    run = copy.deepcopy(run)
    context = {
        "decision_id": decision_id,
        "decision_type": "existing_product_improvement_selection" if run["run_type"] == "existing-project" else "new_product_candidate_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "repository": run["repository"],
        "target": copy.deepcopy(target),
    }
    run["pending_decision_context"] = context
    save_state(run, run_path)
    _atomic_json(pending_context_path, context)
    _atomic_json(
        prompt_path,
        {
            "schema_version": 1,
            "run_id": run["run_id"],
            "decision_context": context,
            "callback_contract": {
                "approve": f"m8:v1:approve:{decision_id}",
                "reject": f"m8:v1:reject:{decision_id}",
                "defer": f"m8:v1:defer:{decision_id}",
                "trusted_context_source": "pending_decision_context",
            },
            "telegram_send_state": "ready_after_persistence",
        },
    )
    return {"send_allowed": True, "write_order": ["run_state", "pending_decision_context", "telegram_prompt"]}


def _matching_product_decision(run, observations):
    context = run.get("pending_decision_context") or {}
    decision_id = context.get("decision_id")
    if not decision_id:
        return None
    invalidated = {item for item in (observations.get("invalidated_product_decision_ids") or []) if isinstance(item, str)}
    matches = []
    for decision in observations.get("product_decisions") or []:
        if decision.get("decision_id") in invalidated:
            continue
        if decision.get("decision_id") == decision_id and decision.get("source_run") == run["run_id"]:
            matches.append(decision)
    if len(matches) > 1:
        raise SupervisorError("contradictory duplicate product decision evidence")
    return matches[0] if matches else None


def _issue_observation(run, observations):
    issues = []
    expected = run["work_item_id"]
    proposal = run.get("proposal_id")
    repository = run.get("repository")
    expected_title = _expected_issue_title(run)
    strict_identity = bool(expected_title)
    for issue in observations.get("github_issues") or []:
        body = issue.get("body") or ""
        work_matches = issue.get("work_item_id") == expected or expected in body
        proposal_matches = not strict_identity or issue.get("proposal_id") == proposal or (proposal and proposal in body)
        repository_matches = not issue.get("repository") or issue.get("repository") == repository
        title_matches = not strict_identity or issue.get("title") == expected_title
        if work_matches and proposal_matches and repository_matches and title_matches:
            issues.append(issue)
    if len(issues) > 1:
        raise SupervisorError("ambiguous Issue observation for work item")
    if not issues:
        return None
    issue = copy.deepcopy(issues[0])
    labels = set(issue.get("labels") or [])
    result = {"github_issue": issue}
    linked_prs = [pr for pr in issue.get("linked_pull_requests") or [] if isinstance(pr, dict) and pr.get("number")]
    if len(linked_prs) > 1:
        raise SupervisorError("ambiguous linked PR observation for work item")
    if linked_prs:
        result["pull_request"] = copy.deepcopy(linked_prs[0])
    if AGENT_DONE_LABEL in labels or issue.get("terminal_label") == AGENT_DONE_LABEL:
        result["agent_done"] = True
    if labels.intersection(MONOTONIC_AGENT_READY_LABELS) or issue.get("terminal_label") == AGENT_DONE_LABEL or linked_prs:
        result["agent_ready_decision"] = "approved"
    return result


def _matching_issue_ready_decision(run, observations):
    superseded = {
        item for item in (observations.get("superseded_issue_ready_decision_ids") or []) if isinstance(item, str) and item
    }
    matches = []
    for decision in observations.get("issue_ready_decisions") or []:
        if decision.get("decision_id") in superseded:
            continue
        if (
            decision.get("run_id") == run.get("run_id")
            and decision.get("work_item_id") == run.get("work_item_id")
            and decision.get("proposal_id") == run.get("proposal_id")
        ):
            matches.append(decision)
    results = {item.get("result") for item in matches}
    if len(results) > 1:
        raise SupervisorError("contradictory issue-ready decision evidence")
    return matches[0] if matches else None


def _normalized_observations(run, observations):
    normalized = {}
    event = None
    product = _matching_product_decision(run, observations)
    if product:
        if product.get("result") == "selected":
            normalized["product_decision"] = "selected"
        elif product.get("result") == "rejected":
            normalized["product_decision"] = "rejected"
        elif product.get("result") == "deferred":
            normalized["product_decision"] = "deferred"
        else:
            raise SupervisorError("contradictory product decision result")
        event = {"kind": "product_decision", "decision_id": product["decision_id"], "result": product["result"]}
    if observations.get("fleet_status"):
        normalized["fleet_status"] = observations["fleet_status"]
    issue = _issue_observation(run, observations)
    if issue:
        normalized.update(issue)
        if issue.get("agent_ready_decision"):
            event = event or {"kind": "agent_ready", "issue_number": issue["github_issue"]["number"]}
    kit = observations.get("koki_agent_kit") or {}
    if kit.get("agent_ready_consumed"):
        normalized["agent_ready_decision"] = "approved"
        event = event or {"kind": "agent_ready_consumed", "issue_number": kit.get("issue_number")}
    if "implementation_running" in kit:
        normalized["implementation_running"] = kit["implementation_running"]
        event = event or {"kind": "implementation_running"}
    if "write_approval" in kit:
        normalized["write_approval"] = kit["write_approval"]
        event = event or {"kind": "write_approval", "result": kit["write_approval"]}
    if observations.get("pull_request") and "pull_request" not in normalized:
        normalized["pull_request"] = copy.deepcopy(observations["pull_request"])
        event = event or {"kind": "pull_request", "number": observations["pull_request"].get("number")}
    merge_approval = observations.get("merge_approval") or {}
    if merge_approval.get("approved"):
        recorded = run.get("external_identities", {}).get("pull_request_number")
        observed_pr = (observations.get("pull_request") or {}).get("number")
        approved_pr = merge_approval.get("pr_number")
        expected = recorded or observed_pr
        if expected and approved_pr and approved_pr != expected:
            raise SupervisorError("contradictory merge approval PR identity")
        normalized["final_merge_decision"] = "approved"
    if "agent_done" in observations:
        normalized["agent_done"] = observations["agent_done"]
    return normalized, event


def supervise_once(run, observations, *, root=None, create_issue=None, add_issue_label=None, state_dir=None):
    from scripts.issue_ready_scope_supersession import apply_scope_superseded_reopen

    run = copy.deepcopy(run)
    observations = copy.deepcopy(observations or {})
    run = apply_scope_superseded_reopen(run, observations)
    issue_ready = _matching_issue_ready_decision(run, observations)
    already_issued = bool((run.get("external_identities") or {}).get("github_issue_number"))
    already_applied = (run.get("issue_ready_gate") or {}).get("agent_ready_label_applied") is True
    reused = [
        item
        for item in observations.get(EARLIER_RUN_INSTANCE_DECISIONS) or []
        if item.get("decision_type") == "agent_ready_confirmation" and item.get("result") == "ready"
    ]
    if reused and not already_issued and run.get("state") not in TERMINAL_STATES:
        ids = ", ".join(sorted({str(item.get("decision_id")) for item in reused}))
        blocked = _block(
            run,
            f"run id reused: Issue Ready {ids} was approved for an earlier instance of {run['run_id']}; "
            "this run duplicates work that already reached GitHub",
        )
        event = {"kind": "run_identity_reused", "run_id": run["run_id"], "decision_ids": sorted({item.get("decision_id") for item in reused})}
        return {"run": blocked, "trusted_event": event, "last_transition": blocked["transitions"][-1]}
    if issue_ready and issue_ready.get("result") == "ready" and not (already_issued and already_applied):
        try:
            executed = execute_authorized_issue_ready(
                run,
                issue_ready,
                root=root,
                state_dir=state_dir,
                create_issue=create_issue or live_create_github_issue,
                add_issue_label=add_issue_label or live_add_issue_label,
                observed_issues=observations.get("github_issues"),
            )
        except IssueReadyError as exc:
            raise SupervisorError(f"issue-ready execution failed: {exc}") from exc
        run = executed["run"]
        observations["github_issues"] = executed["github_issues"]
    normalized, event = _normalized_observations(run, observations)
    decisions = {}
    if "product_decision" in normalized:
        decisions["product"] = normalized.pop("product_decision")
    if issue_ready and issue_ready.get("result") == "rejected":
        decisions["agent_ready"] = "rejected"
        normalized.pop("agent_ready_decision", None)
        event = {"kind": "issue_ready", "result": "rejected", "run_id": run["run_id"]}
    elif issue_ready and issue_ready.get("result") == "deferred":
        decisions["agent_ready"] = "deferred"
        normalized.pop("agent_ready_decision", None)
        event = {"kind": "issue_ready", "result": "deferred", "run_id": run["run_id"]}
    elif issue_ready and issue_ready.get("result") == "duplicate":
        decisions["pre_implementation_review"] = "duplicate"
        normalized.pop("agent_ready_decision", None)
        event = {
            "kind": "pre_implementation_review",
            "decision_id": run.get("pending_decision_context", {}).get("decision_id"),
            "result": "duplicate",
        }
    elif normalized.pop("agent_ready_decision", None) == "approved":
        decisions["agent_ready"] = "approved"
    if normalized.pop("final_merge_decision", None) == "approved":
        decisions["final_merge"] = "approved"
    artifact_states = {"FLEET_ACTIVE", "ISSUE_DRAFT_READY", "WAITING_AGENT_READY_CONFIRMATION"}
    product_selected_now = run.get("state") == "WAITING_PRODUCT_DECISION" and decisions.get("product") == "selected"
    fleet_active_now = run.get("state") == "WAITING_FLEET_ACTIVE" and normalized.get("fleet_status") == "ACTIVE"
    if run.get("run_type") == "existing-project" and (product_selected_now or fleet_active_now or run.get("state") in artifact_states):
        run = _prepare_issue_artifacts(run, root=root, state_dir=state_dir)
    try:
        next_run = advance_run(run, observations=normalized, decisions=decisions, root=root)
    except ProductionV1Error as exc:
        raise SupervisorError(str(exc)) from exc
    next_run = reconcile_waiting_agent_ready_gate(next_run)
    _assert_no_authority_expansion(next_run)
    return {"run": next_run, "trusted_event": event, "last_transition": next_run["transitions"][-1] if next_run.get("transitions") else None}


def _assert_no_authority_expansion(run):
    authority = run.get("authority") or {}
    forbidden = {
        "agent_ready_auto_added",
        "implementation_write_approved",
        "auto_merge_allowed",
        "target_repository_write_allowed",
        "fleet_self_authorized",
    }
    widened = [name for name in forbidden if authority.get(name) is True]
    if widened:
        raise SupervisorError(f"human approval authority widened: {', '.join(sorted(widened))}")


def supervisor_status(state_dir=DEFAULT_STATE_DIR, *, run_id=None, pid_file=DEFAULT_PID_FILE, launch_agent_running=None, launch_agent_details=None):
    state_dir = resolve_state_dir(state_dir)
    report = active_run_report(state_dir, run_id=run_id)
    launch_running = _launch_agent_running() if launch_agent_running is None else bool(launch_agent_running)
    pid_running = _pid_running(pid_file)
    running = pid_running or launch_running
    payload = {"supervisor": "running" if running else "stopped"}
    details = launch_agent_details or {}
    if launch_running and not pid_running and details.get("last_exit_code"):
        payload["supervisor"] = "unhealthy"
        payload["health_reason"] = "launch_agent_running_without_matching_supervisor_pid"
    if report["status"] != "active":
        payload.update({"active_run_id": None, "state": None, "pending_human_gate": None, "last_trusted_event": None, "last_transition": None})
        return payload
    run_ref = report["run"]
    run = reconcile_waiting_agent_ready_gate(load_state(run_ref["path"]))
    gate = run.get("pending_gate") or {}
    payload.update(
        {
            "active_run_id": run["run_id"],
            "repository": run["repository"],
            "state": run["state"],
            "pending_human_gate": gate.get("gate"),
            "last_trusted_event": run.get("last_trusted_event"),
            "last_transition": run["transitions"][-1] if run.get("transitions") else None,
            "issue": run.get("external_identities", {}).get("github_issue_number") or run.get("external_identities", {}).get("github_issue_url"),
            "pr": run.get("external_identities", {}).get("pull_request_number") or run.get("external_identities", {}).get("github_pull_request_number"),
            "state_file": run_ref["path"],
        }
    )
    return payload


def _pid_running(pid_file):
    try:
        pid = int(Path(pid_file).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return _pid_matches_supervisor(pid)


def _pid_matches_supervisor(pid):
    try:
        completed = subprocess.run(["ps", "-p", str(pid), "-o", "command="], check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError):
        return False
    command = completed.stdout.strip()
    return "production_v1_supervisor.py" in command and " start" in command


def _supervisor_already_running(pid_file):
    return _pid_running(pid_file)


def _launch_agent_running(label=LAUNCH_AGENT_LABEL):
    try:
        completed = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError):
        return False
    text = completed.stdout + completed.stderr
    return "state = running" in text or "PID =" in text


def validate_launch_agent_plist(path=DEFAULT_LAUNCH_AGENT_PLIST):
    with Path(path).open("rb") as fh:
        payload = plistlib.load(fh)
    args = payload.get("ProgramArguments")
    if not isinstance(args, list) or not args:
        raise SupervisorError("LaunchAgent ProgramArguments missing")
    env = payload.get("EnvironmentVariables") or {}
    return {
        "label": payload.get("Label"),
        "program": args[0],
        "uses_project_interpreter": args[0] == str(Path.cwd() / ".venv/bin/python"),
        "has_pid_file": "--pid-file" in args,
        "has_fixed_run_id": "--run-id" in args,
        "run_id": args[args.index("--run-id") + 1] if "--run-id" in args and args.index("--run-id") + 1 < len(args) else None,
        "state_dir": args[args.index("--state-dir") + 1] if "--state-dir" in args and args.index("--state-dir") + 1 < len(args) else None,
        "working_directory": payload.get("WorkingDirectory"),
        "path": env.get("PATH", ""),
        "stdout": payload.get("StandardOutPath"),
        "stderr": payload.get("StandardErrorPath"),
        "keep_alive": bool(payload.get("KeepAlive")),
    }


def send_continuous_loop_product_decision(context, *, target):
    return send_m8_button_prompt_via_openclaw(context, target=target)


def build_continuous_loop_sender():
    def _send(prompt):
        context = prompt.get("decision_context")
        if not isinstance(context, dict):
            raise SupervisorError("continuous-loop prompt missing decision_context")
        target = resolve_telegram_target() if telegram_target_required() else None
        return send_continuous_loop_product_decision(context, target=target)

    return _send


def send_ledger_decision_card(text, presentation):
    """Sender for decision reissue outside the loop / Issue Ready gates (authority transport only)."""
    target = resolve_telegram_target() if telegram_target_required() else None
    return send_prompt_via_openclaw(text, target=target, presentation=presentation)


def _telegram_status_message(run, event):
    if not event:
        return None
    if event["kind"] == "product_decision" and event.get("result") == "selected":
        return f"承認を確認しました。\nProduction V1 Run {run['run_id']} を再開します。"
    if event["kind"] == "implementation_running":
        return "実装を開始しました。\n次の人間操作が必要になるまで自動で進めます。"
    if run["state"] == "WAITING_FINAL_MERGE":
        pr = run.get("external_identities", {}).get("pull_request_number")
        return f"PR #{pr} の検証が完了しました。\nmerge判断をお願いします。"
    if run["state"] == "COMPLETE":
        ids = run.get("external_identities", {})
        return "\n".join(
            [
                f"Production V1 Run {run['run_id']} COMPLETE",
                f"Issue #{ids.get('github_issue_number')} / PR #{ids.get('pull_request_number')}",
                "Verification PASS",
                "M9 feedback recorded",
            ]
        )
    return None


def replay_historical_runs(root):
    run_001 = historical_replay(root, "bookshelf-evo-001")
    run_002 = load_state(Path(root) / "docs/production-v1-run-002-state.json")
    return {
        "run_001": {
            "state": run_001["state"],
            "issue": run_001["external_identities"].get("github_issue_number"),
            "pr": run_001["external_identities"].get("pull_request_number"),
            "manual_codex_resume_required_with_supervisor": False,
            "manual_codex_reconcile_required_with_supervisor": False,
        },
        "run_002": {
            "state": run_002["state"],
            "issue": run_002["external_identities"].get("github_issue_number"),
            "pr": run_002["external_identities"].get("github_pull_request_number") or run_002["external_identities"].get("pull_request_number"),
            "manual_codex_resume_required_with_supervisor": False,
            "manual_codex_reconcile_required_with_supervisor": False,
        },
        "external_mutations": [],
    }


def _merge_observations(base, extra):
    merged = copy.deepcopy(base or {})
    for key, value in (extra or {}).items():
        if key in {"product_decisions", "issue_ready_decisions"}:
            merged[key] = list(merged.get(key) or []) + list(value or [])
        elif key not in merged:
            merged[key] = copy.deepcopy(value)
    return merged


def _parse_owner_repo(repository):
    if not isinstance(repository, str) or repository.count("/") != 1:
        raise SupervisorError("malformed repository identity")
    owner, repo = repository.split("/", 1)
    if not owner or not repo:
        raise SupervisorError("malformed repository identity")
    return f"{owner}/{repo}"


def _expected_issue_title(run):
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    title = proposal.get("title") or EXPECTED_ISSUE_TITLES.get(run.get("work_item_id"))
    return title if isinstance(title, str) and title.strip() else None


def _issue_labels(issue):
    labels = []
    for label in issue.get("labels") or []:
        if isinstance(label, str):
            name = label
        elif isinstance(label, dict):
            name = label.get("name")
        else:
            name = None
        if isinstance(name, str) and name:
            labels.append(name)
    return labels


def _gh_api_get(endpoint, *fields):
    gh = next((candidate for candidate in DEFAULT_GH_PATHS if candidate == "gh" or Path(candidate).exists()), "gh")
    gh = shutil.which(gh) or gh
    completed = subprocess.run(
        [gh, "api", "-X", "GET", endpoint, *[part for name, value in fields for part in ("-f", f"{name}={value}")]],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def _gh_api_search_issues(query):
    payload = _gh_api_get("search/issues", ("q", query))
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return payload
    detailed_items = []
    for item in items:
        number = item.get("number") if isinstance(item, dict) else None
        repo_url = item.get("repository_url") if isinstance(item, dict) else None
        repository = repo_url.rsplit("/repos/", 1)[-1] if isinstance(repo_url, str) and "/repos/" in repo_url else None
        if isinstance(number, int) and repository:
            detailed_items.append(_gh_api_get(f"repos/{repository}/issues/{number}"))
        else:
            detailed_items.append(item)
    return {**payload, "items": detailed_items}


def _load_linked_pull_requests(repository, issue_number):
    payload = _gh_api_search_issues(f"repo:{repository} is:pr \"#{issue_number}\"")
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SupervisorError("malformed GitHub PR observation")
    linked = []
    marker = f"#{issue_number}"
    for item in items:
        if not isinstance(item, dict) or not item.get("pull_request"):
            continue
        body = item.get("body") or ""
        title = item.get("title") or ""
        if marker not in body and marker not in title:
            continue
        pr_payload = _gh_api_get(f"repos/{repository}/pulls/{item['number']}")
        linked.append(_pull_request_observation(pr_payload))
    return linked


def _pull_request_observation(pr_payload):
    if not isinstance(pr_payload, dict) or not isinstance(pr_payload.get("number"), int):
        raise SupervisorError("malformed GitHub PR observation")
    state = "MERGED" if pr_payload.get("merged") or pr_payload.get("merged_at") else str(pr_payload.get("state") or "").upper()
    return {
        "number": pr_payload.get("number"),
        "state": state,
        "merge_sha": pr_payload.get("merge_commit_sha") or pr_payload.get("merge_sha"),
        "merged_at": pr_payload.get("merged_at"),
        "url": pr_payload.get("html_url") or pr_payload.get("url"),
    }


def _bound_github_issue_observation(run, issue_number, pr_number, *, get_json):
    repository = _parse_owner_repo(run["repository"])
    work_item_id = run["work_item_id"]
    proposal_id = run.get("proposal_id")
    expected_title = _expected_issue_title(run)
    try:
        item = get_json(f"repos/{repository}/issues/{issue_number}")
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError, TypeError) as exc:
        raise SupervisorError("GitHub Issue observation failed") from exc
    if not isinstance(item, dict) or item.get("number") != issue_number:
        raise SupervisorError("GitHub Issue observation failed")
    body = item.get("body") or ""
    issue = {
        "number": item.get("number"),
        "url": item.get("html_url") or item.get("url"),
        "state": str(item.get("state") or "").upper(),
        "title": item.get("title"),
        "body": body,
        "labels": _issue_labels(item),
        "work_item_id": work_item_id if work_item_id in body else item.get("work_item_id"),
        "proposal_id": proposal_id if proposal_id and proposal_id in body else item.get("proposal_id"),
        "repository": repository,
    }
    identity_ok = (
        (issue["work_item_id"] == work_item_id or (isinstance(work_item_id, str) and work_item_id in body))
        and (not expected_title or issue["title"] == expected_title)
    )
    if not identity_ok:
        return {"github_issues": []}
    issue["work_item_id"] = work_item_id
    if proposal_id:
        issue["proposal_id"] = proposal_id
    if pr_number:
        try:
            pr_payload = get_json(f"repos/{repository}/pulls/{pr_number}")
        except (OSError, subprocess.CalledProcessError, json.JSONDecodeError, TypeError) as exc:
            raise SupervisorError("GitHub PR observation failed") from exc
        linked = _pull_request_observation(pr_payload)
        if linked.get("number") != pr_number:
            raise SupervisorError("contradictory bound PR identity")
        issue["linked_pull_requests"] = [linked]
    return {"github_issues": [issue]}


def load_github_issue_observation(run, *, run_gh_api=None, get_json=None):
    identities = run.get("external_identities") or {}
    recorded_issue = identities.get("github_issue_number")
    recorded_pr = identities.get("pull_request_number")
    if recorded_issue and run_gh_api is None:
        return _bound_github_issue_observation(
            run,
            recorded_issue,
            recorded_pr,
            get_json=get_json or _gh_api_get,
        )
    repository = _parse_owner_repo(run["repository"])
    work_item_id = run["work_item_id"]
    proposal_id = run.get("proposal_id")
    expected_title = _expected_issue_title(run)
    query_parts = [f"repo:{repository}", "is:issue", work_item_id]
    if proposal_id:
        query_parts.append(proposal_id)
    if expected_title:
        query_parts.append(f'"{expected_title}"')
    injected_gh_api = run_gh_api is not None
    run_gh_api = run_gh_api or _gh_api_search_issues
    try:
        payload = run_gh_api(" ".join(query_parts))
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise SupervisorError("GitHub Issue observation failed") from exc

    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SupervisorError("malformed GitHub Issue observation")

    issues = []
    for item in items:
        if not isinstance(item, dict):
            raise SupervisorError("malformed GitHub Issue observation")
        repo_url = item.get("repository_url")
        item_repository = repo_url.rsplit("/repos/", 1)[-1] if isinstance(repo_url, str) and "/repos/" in repo_url else item.get("repository")
        body = item.get("body") or ""
        labels = _issue_labels(item)
        issue = {
            "number": item.get("number"),
            "url": item.get("html_url") or item.get("url"),
            "state": str(item.get("state") or "").upper(),
            "title": item.get("title"),
            "body": body,
            "labels": labels,
            "work_item_id": work_item_id if work_item_id in body else item.get("work_item_id"),
            "proposal_id": proposal_id if proposal_id and proposal_id in body else item.get("proposal_id"),
            "repository": item_repository,
        }
        if isinstance(item.get("linked_pull_requests"), list):
            issue["linked_pull_requests"] = copy.deepcopy(item["linked_pull_requests"])
        if (
            isinstance(issue["number"], int)
            and issue["repository"] == repository
            and issue["title"] == expected_title
            and issue["work_item_id"] == work_item_id
            and (not proposal_id or issue["proposal_id"] == proposal_id)
        ):
            if not injected_gh_api and "linked_pull_requests" not in issue:
                issue["linked_pull_requests"] = _load_linked_pull_requests(repository, issue["number"])
            issues.append(issue)
    if len(issues) > 1:
        raise SupervisorError("ambiguous Issue observation for work item")
    return {"github_issues": issues}


def load_fleet_status_observation(repository, *, registry_path=DEFAULT_FLEET_REGISTRY_PATH):
    try:
        match = load_matching_fleet_repository(repository, registry_path=registry_path)
    except FleetRegistryError as exc:
        raise SupervisorError(str(exc)) from exc
    return {"fleet_status": match["state"]}


def _repo_state_dir(repository):
    owner, name = _parse_owner_repo(repository).split("/", 1)
    return f"{owner}--{name}"


def _read_optional_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _exact_agent_kit_record(record, run):
    if not isinstance(record, dict):
        return False
    owner, name = _parse_owner_repo(run["repository"]).split("/", 1)
    return record.get("repositoryOwner") == owner and record.get("repositoryName") == name and record.get("issueNumber") == run.get("external_identities", {}).get("github_issue_number")


def _dispatch_requests_for_issue(state_root, run):
    issue_number = run.get("external_identities", {}).get("github_issue_number")
    if not issue_number:
        return []
    root = Path(state_root) / "dispatch-requests" / _repo_state_dir(run["repository"]) / f"issue-{issue_number}"
    requests = []
    for path in sorted(root.glob("*.json")):
        payload = _read_optional_json(path)
        if _exact_agent_kit_record(payload, run):
            requests.append(payload)
    return requests


def _consumed_write_approval(state_root, run):
    issue_number = run.get("external_identities", {}).get("github_issue_number")
    if not issue_number:
        return None
    root = Path(state_root) / "notifications" / "actions"
    matches = []
    for path in root.glob("*/*/interaction.json"):
        payload = _read_optional_json(path)
        if not _exact_agent_kit_record(payload, run):
            continue
        if payload.get("notificationEventType") != "approval-needed":
            continue
        if payload.get("state") == "consumed" and payload.get("resultAction") == "approve":
            matches.append(payload)
    if len(matches) > 1:
        matches.sort(key=lambda item: item.get("consumedAt") or "")
    return matches[-1] if matches else None


def load_koki_agent_kit_observation(run, *, state_root=DEFAULT_AGENT_KIT_STATE_ROOT):
    issue_number = run.get("external_identities", {}).get("github_issue_number")
    if not issue_number:
        return {"koki_agent_kit": {}}
    repo_dir = _repo_state_dir(run["repository"])
    root = Path(state_root)
    read_claim = _read_optional_json(root / "claims" / repo_dir / f"issue-{issue_number}" / "claim.json")
    write_claim = _read_optional_json(root / "write-claims" / repo_dir / f"issue-{issue_number}" / "claim.json")
    if read_claim and not _exact_agent_kit_record(read_claim, run):
        raise SupervisorError("koki-agent-kit read claim identity mismatch")
    if write_claim and not _exact_agent_kit_record(write_claim, run):
        raise SupervisorError("koki-agent-kit write claim identity mismatch")

    dispatch_requests = _dispatch_requests_for_issue(root, run)
    approval = _consumed_write_approval(root, run)
    kit = {
        "read_claim_state": read_claim.get("state") if read_claim else None,
        "write_claim_state": write_claim.get("state") if write_claim else None,
        "dispatch_state": dispatch_requests[-1].get("state") if dispatch_requests else None,
        "issue_number": issue_number,
    }
    if read_claim and read_claim.get("state") in {"analyzed", "blocked", "failed"}:
        kit["agent_ready_consumed"] = True
    if approval and dispatch_requests:
        kit["write_approval"] = "approved"
        kit["write_approval_consumed_at"] = approval.get("consumedAt")
    if write_claim and write_claim.get("state") in {"running", "committed", "pushed", "pr-open", "merged"}:
        kit["implementation_running"] = True
    observations = {"koki_agent_kit": kit}
    if write_claim and write_claim.get("pullRequestNumber"):
        pr_state = "MERGED" if write_claim.get("state") == "merged" else "OPEN"
        observations["pull_request"] = {
            "number": write_claim["pullRequestNumber"],
            "state": pr_state,
            "merge_sha": write_claim.get("mergedCommitSha"),
        }
    if write_claim and write_claim.get("state") == "merged":
        observations["merge_approval"] = {"approved": True, "pr_number": write_claim.get("pullRequestNumber")}
        observations["agent_done"] = True
    return observations


def _parse_timestamp(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _recorded_before_run(decision, run):
    observed = _parse_timestamp(decision.get("observed_at"))
    created = _parse_timestamp(run.get("created_at"))
    return bool(observed and created and observed < created)


def _separate_earlier_run_instance_decisions(observations, run):
    """Run ids are deterministic, so a recreated run shares its id with an earlier instance.

    Issue Ready decisions observed before this instance was created belong to that earlier instance
    and must not authorize this one. They are moved aside so the supervisor can recognise the reuse.
    Product decisions are not separated: their observed_at may be inherited from the prompt context.
    """
    if "issue_ready_decisions" not in observations:
        return observations
    run_id = run.get("run_id")
    earlier = list(observations.get(EARLIER_RUN_INSTANCE_DECISIONS) or [])
    kept = []
    for decision in observations.get("issue_ready_decisions") or []:
        if isinstance(decision, dict) and decision.get("run_id") == run_id and _recorded_before_run(decision, run):
            earlier.append(decision)
        else:
            kept.append(decision)
    separated = dict(observations)
    separated["issue_ready_decisions"] = kept
    if earlier:
        separated[EARLIER_RUN_INSTANCE_DECISIONS] = earlier
    return separated


def _load_observations(
    path,
    *,
    run=None,
    decision_log_path=DEFAULT_DECISION_LOG,
    fleet_registry_path=DEFAULT_FLEET_REGISTRY_PATH,
    agent_kit_state_root=DEFAULT_AGENT_KIT_STATE_ROOT,
    github_issue_loader=None,
    agent_kit_loader=None,
    issue_ready_log_path=DEFAULT_ISSUE_READY_LOG,
):
    observations = {}
    if not path:
        observations = {}
    else:
        observations = json.loads(Path(path).read_text(encoding="utf-8"))
    decision_log_path = resolve_state_file(decision_log_path)
    issue_ready_log_path = resolve_state_file(issue_ready_log_path)
    observations = _merge_observations(observations, load_product_decision_observations(decision_log_path))
    observations = _merge_observations(observations, load_issue_ready_observations(issue_ready_log_path))
    if run:
        observations = _separate_earlier_run_instance_decisions(observations, run)
    if run and "fleet_status" not in observations:
        observations = _merge_observations(observations, load_fleet_status_observation(run["repository"], registry_path=fleet_registry_path))
    if run and run.get("state") in GITHUB_ISSUE_REFRESH_STATES and "github_issues" not in observations:
        loader = github_issue_loader or load_github_issue_observation
        observations = _merge_observations(observations, loader(run))
    if run and "koki_agent_kit" not in observations:
        loader = agent_kit_loader or (lambda current_run: load_koki_agent_kit_observation(current_run, state_root=agent_kit_state_root))
        observations = _merge_observations(observations, loader(run))
    return observations


def supervise_once_from_paths(
    run_path,
    *,
    observations_file=None,
    decision_log_path=DEFAULT_DECISION_LOG,
    fleet_registry_path=DEFAULT_FLEET_REGISTRY_PATH,
    agent_kit_state_root=DEFAULT_AGENT_KIT_STATE_ROOT,
    github_issue_loader=None,
    agent_kit_loader=None,
    root=None,
    issue_ready_log_path=DEFAULT_ISSUE_READY_LOG,
):
    run = load_state(run_path)
    result = supervise_once(
        run,
        _load_observations(
            observations_file,
            run=run,
            decision_log_path=decision_log_path,
            fleet_registry_path=fleet_registry_path,
            agent_kit_state_root=agent_kit_state_root,
            github_issue_loader=github_issue_loader,
            agent_kit_loader=agent_kit_loader,
            issue_ready_log_path=issue_ready_log_path,
        ),
        root=root,
        state_dir=Path(run_path).parent,
    )
    if result["run"] != run:
        result["run"]["last_trusted_event"] = result["trusted_event"]
        save_state(result["run"], run_path)
    return result


def _write_pid(pid_file):
    if _supervisor_already_running(pid_file):
        raise SupervisorError("supervisor already running")
    Path(pid_file).write_text(f"{os.getpid()}\n", encoding="utf-8")


def _stop_pid(pid_file):
    try:
        pid = int(Path(pid_file).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return {"status": "stopped"}
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return {"status": "stopped"}
    return {"status": "stop_requested", "pid": pid}


def _maintain_decision_delivery(state_dir, sender):
    """Per-tick Human Decision delivery maintenance; independent of loop pause and product generation."""
    try:
        maintenance = maintain_pending_decision_delivery(state_dir, sender=sender)
    except Exception as exc:
        print(f"Product Decision delivery maintenance failed: {exc}", flush=True)
        maintenance = None
    if maintenance and maintenance.get("result") in {"redelivered", "reissued", "failed", "blocked"}:
        print(f"Product Decision delivery maintenance: {json.dumps(maintenance, sort_keys=True)}", flush=True)
    try:
        reissued = reconcile_pending_product_decisions(state_dir, send=send_ledger_decision_card)
    except Exception as exc:
        print(f"Pending Product Decision reissue failed: {exc}", flush=True)
        reissued = []
    for item in reissued:
        print(f"Pending Product Decision reissue: {json.dumps(item, sort_keys=True)}", flush=True)
    return maintenance


def _canonicalize_state_args(args):
    """Resolve the runtime state dir (migrating legacy docs/ state) before any read or write."""
    state_dir = prepare_runtime_state(args.state_dir)
    args.state_dir = state_dir
    args.decision_log = resolve_state_file(args.decision_log, state_dir)
    args.issue_ready_log = state_dir / Path(DEFAULT_ISSUE_READY_LOG).name
    return args


def _run_loop(args):
    try:
        _canonicalize_state_args(args)
    except RuntimeStateError as exc:
        print(f"Production V1 runtime state unavailable (fail closed): {exc}", flush=True)
        return 2
    try:
        _write_pid(args.pid_file)
    except SupervisorError as exc:
        print(str(exc), flush=True)
        return 0
    stopping = {"value": False}

    def _handle_stop(_signum, _frame):
        stopping["value"] = True

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    sender = None
    while not stopping["value"]:
        if sender is None:
            sender = build_continuous_loop_sender()
        _maintain_decision_delivery(args.state_dir, sender)
        result = continuous_loop_once(
            args.state_dir,
            sender=sender,
            product_repository_path=default_bookshelf_product_repository(),
        )
        if result.get("state") == "BLOCKED":
            print(f"Production V1 continuous loop BLOCKED: {result.get('block_reason')}", flush=True)
        try:
            recovery = offpath_recovery_once(
                state_dir=args.state_dir,
                kit_state_root=args.agent_kit_state_root,
                fleet_registry_path=args.fleet_registry,
                dry_run=False,
                send_telegram=True,
            )
            if recovery.get("telegram"):
                telegram = recovery["telegram"]
                print(
                    f"Off-path recovery Telegram ({telegram.get('type')}) "
                    f"decision={telegram.get('decision_id')} messageId={telegram.get('message_id')}",
                    flush=True,
                )
            elif any(item.get("status") in {"applied", "cleared", "kicked"} for item in recovery.get("actions") or []):
                print(f"Off-path recovery actions: {json.dumps(recovery.get('actions'), ensure_ascii=False)}", flush=True)
        except Exception as exc:
            print(f"Off-path recovery watcher failed: {exc}", flush=True)
        report = active_run_report(args.state_dir, run_id=args.run_id)
        active_items = []
        if report["status"] == "active":
            active_items = [report["run"]]
        elif report.get("active_runs"):
            # Multiple concurrent product runs are allowed; advance each independently.
            active_items = list(report["active_runs"])
            if len(active_items) > 1:
                print(
                    f"Production V1 supervising {len(active_items)} active runs: "
                    + ", ".join(item.get("run_id") or "?" for item in active_items),
                    flush=True,
                )
        for active in active_items:
            state_path = active["path"]
            run = load_state(state_path)
            try:
                result = supervise_once(
                    run,
                    _load_observations(
                        args.observations_file,
                        run=run,
                        decision_log_path=args.decision_log,
                        fleet_registry_path=args.fleet_registry,
                        agent_kit_state_root=args.agent_kit_state_root,
                        github_issue_loader=load_github_issue_observation,
                        issue_ready_log_path=args.issue_ready_log,
                    ),
                    root=Path.cwd(),
                    state_dir=Path(args.state_dir),
                )
            except SupervisorError as exc:
                print(f"Production V1 run {run.get('run_id')} supervision failed: {exc}", flush=True)
                continue
            if result["run"] != run:
                result["run"]["last_trusted_event"] = result["trusted_event"]
                save_state(result["run"], state_path)
                message = _telegram_status_message(result["run"], result["trusted_event"])
                if message:
                    print(message, flush=True)
            if result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION":
                try:
                    sent = maybe_send_issue_ready_prompt(
                        result["run"],
                        root=Path.cwd(),
                        state_dir=Path(args.state_dir),
                        sender=build_issue_ready_sender(),
                    )
                except Exception as exc:
                    print(f"Issue Review Telegram send failed: {exc}", flush=True)
                else:
                    if sent.get("send_status") == "blocked":
                        print(f"Issue Review redelivery blocked for {sent['run']['run_id']}: {sent.get('reason')}", flush=True)
                    if sent["run"] != result["run"] or sent.get("send_status") in {"sent", "replaced", "redelivered"}:
                        save_state(sent["run"], state_path)
                        if sent.get("send_status") == "sent":
                            print(f"Issue Review Telegram sent for {sent['run']['run_id']}", flush=True)
                        elif sent.get("send_status") in {"replaced", "redelivered"}:
                            telegram = sent.get("telegram") or {}
                            print(
                                f"Issue Review Telegram replacement sent for {sent['run']['run_id']} messageId={telegram.get('messageId')}",
                                flush=True,
                            )
        time.sleep(args.interval_seconds)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Production V1 autonomous resume supervisor")
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start")
    start.add_argument("--state-dir", help="runtime state dir; defaults to the canonical state root (docs/ is a deprecated alias)")
    start.add_argument("--run-id")
    start.add_argument("--interval-seconds", type=int, default=DEFAULT_INTERVAL_SECONDS)
    start.add_argument("--pid-file", default=str(DEFAULT_PID_FILE))
    start.add_argument("--observations-file")
    start.add_argument("--decision-log", default=str(DEFAULT_DECISION_LOG))
    start.add_argument("--fleet-registry", default=str(DEFAULT_FLEET_REGISTRY_PATH))
    start.add_argument("--agent-kit-state-root", default=str(DEFAULT_AGENT_KIT_STATE_ROOT))
    status = sub.add_parser("status")
    status.add_argument("--state-dir")
    status.add_argument("--run-id")
    status.add_argument("--pid-file", default=str(DEFAULT_PID_FILE))
    stop = sub.add_parser("stop")
    stop.add_argument("--pid-file", default=str(DEFAULT_PID_FILE))
    replay = sub.add_parser("replay")
    replay.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    if args.command == "start":
        return _run_loop(args)
    if args.command == "status":
        print(json.dumps(supervisor_status(args.state_dir, run_id=args.run_id, pid_file=args.pid_file), indent=2, sort_keys=True))
        return 0
    if args.command == "stop":
        print(json.dumps(_stop_pid(args.pid_file), indent=2, sort_keys=True))
        return 0
    print(json.dumps(replay_historical_runs(Path(args.root)), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
