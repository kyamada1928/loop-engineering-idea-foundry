"""Generic completion → M9 feedback → next slice → Telegram Product Decision bridge.

Connects koki-agent-kit terminal evidence (agent:done + merged PR) to idea-foundry
Product Intelligence without a product-specific parallel lifecycle.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.completion_feedback_hold import completion_feedback_hold
from scripts.common_handoff import bounded_handoff_objective
from scripts.decision_identity import (
    build_decision_id,
    build_lineage_machine_id,
    canonical_digest,
    criteria_identities,
    criterion_text,
    machine_token,
)
from scripts.human_decision_transport import telegram_target_required
from scripts.m8_telegram_live_trial import (
    build_m8_button_presentation,
    m8_callback_value,
    require_m8_callback_decision_id,
    resolve_telegram_target,
    sanitize_m8_decision_id,
    send_prompt_via_openclaw,
)
from scripts.portfolio_feedback import (
    append_outcome,
    build_existing_product_learning_context,
    build_new_product_learning_context,
    derive_portfolio_knowledge,
    write_m9_artifacts,
)
from scripts.production_v1_runner import advance_run, create_run, load_state, save_state
from scripts.production_v1_telegram_ledger import find_notifications, mark_notification, record_telegram_notification
from scripts.runtime_state import (
    RuntimeStateError,
    artifact_ref_for_path,
    atomic_write_text,
    completion_receipt_error,
    completion_receipt_name,
    is_state_ref,
    prepare_runtime_state,
    resolve_artifact_ref,
    resolve_state_dir,
    state_ref,
)
from scripts.telegram_product_decisions import render_decision_prompt


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE_DIR = ROOT / "docs"
DEFAULT_KIT_STATE_ROOT = Path.home() / ".local" / "state" / "koki-agent-kit"
DEFAULT_CONSUMPTION_LEDGER = "completion-feedback-consumptions.json"
DEFAULT_PENDING_CONTEXT = "production-v1-current-pending-decision-context.json"
ISSUE_READY_DECISION_LOG = "production-v1-issue-ready-decisions-log.json"
PRODUCT_DECISION_LOG = "m8-telegram-product-decisions-log.json"


class CompletionFeedbackError(ValueError):
    pass


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _atomic_json(path, payload):
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def _repo_dir(repository):
    owner, name = repository.split("/", 1)
    return f"{owner}--{name}"


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_issue_traceability(body):
    body = body or ""
    product_id = None
    work_item_id = None
    source_run = None
    proposal_id = None
    for line in body.splitlines():
        stripped = line.strip().lstrip("-").strip()
        if stripped.startswith("product_id:"):
            product_id = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("work_item_id:"):
            work_item_id = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("source_run:"):
            source_run = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("proposal_id:"):
            proposal_id = stripped.split(":", 1)[1].strip()
    return {
        "product_id": product_id,
        "work_item_id": work_item_id,
        "source_run": source_run,
        "proposal_id": proposal_id,
    }


def parse_issue_acceptance_criteria(body):
    body = body or ""
    lines = body.splitlines()
    collecting = False
    items = []
    for line in lines:
        if line.strip() == "## Acceptance Criteria":
            collecting = True
            continue
        if collecting and line.startswith("## "):
            break
        if collecting and line.strip().startswith("- "):
            items.append(line.strip()[2:].strip())
    return items


def load_kit_write_claim(*, state_root, repository, issue_number):
    path = Path(state_root) / "write-claims" / _repo_dir(repository) / f"issue-{issue_number}" / "claim.json"
    if not path.exists():
        return None
    return _read_json(path)


def load_github_issue(repository, issue_number, *, runner=subprocess.run):
    result = runner(
        [
            "gh",
            "issue",
            "view",
            str(issue_number),
            "--repo",
            repository,
            "--json",
            "number,title,state,labels,body",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise CompletionFeedbackError(f"failed to load GitHub Issue #{issue_number}")
    payload = json.loads(result.stdout)
    labels = []
    for label in payload.get("labels") or []:
        if isinstance(label, str):
            labels.append(label)
        elif isinstance(label, dict) and label.get("name"):
            labels.append(label["name"])
    return {
        "number": payload["number"],
        "title": payload.get("title"),
        "state": payload.get("state"),
        "labels": labels,
        "body": payload.get("body") or "",
    }


def load_github_pull_request(repository, pull_request_number, *, runner=subprocess.run):
    result = runner(
        [
            "gh",
            "pr",
            "view",
            str(pull_request_number),
            "--repo",
            repository,
            "--json",
            "number,title,state,mergedAt,mergeCommit,isDraft",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise CompletionFeedbackError(f"failed to load GitHub PR #{pull_request_number}")
    payload = json.loads(result.stdout)
    merge_commit = payload.get("mergeCommit") if isinstance(payload.get("mergeCommit"), dict) else {}
    return {
        "number": payload["number"],
        "title": payload.get("title"),
        "state": payload.get("state"),
        "merged_at": payload.get("mergedAt"),
        "merge_sha": merge_commit.get("oid"),
        "is_draft": bool(payload.get("isDraft")),
    }


LINEAGE_SCHEMA_VERSION = 1
LINEAGE_FROM_RUN = "run"
LINEAGE_LEGACY_WORK_ITEM = "legacy_work_item"
LINEAGE_LEGACY_PROPOSAL = "legacy_proposal"
LINEAGE_AMBIGUOUS = "LINEAGE_AMBIGUOUS"
LINEAGE_CONFLICT = "LINEAGE_CONFLICT"
LINEAGE_HANDOFF_MISSING = "LINEAGE_HANDOFF_MISSING"
LEGACY_LINEAGE_AMBIGUOUS = "LEGACY_LINEAGE_AMBIGUOUS"


class LineageError(CompletionFeedbackError):
    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")
        self.code = code


def handoff_identity(handoff, handoff_ref):
    """Stable Common Handoff identity from canonical lineage ids (never from titles).

    A goal handoff and its slice handoffs share product/proposal/work item/source run, so the
    immutable repository-relative artifact ref is part of the identity.
    """
    explicit = _string(handoff.get("handoff_id"))
    if explicit:
        return explicit
    traceability = handoff.get("traceability") if isinstance(handoff.get("traceability"), dict) else {}
    material = {
        "product_id": _string(handoff.get("product_id")),
        "proposal_id": _string(handoff.get("proposal_id") or traceability.get("proposal_id")),
        "work_item_id": _string(handoff.get("work_item_id")),
        "source_run": _string(handoff.get("source_run") or traceability.get("source_run")),
        "handoff_ref": str(handoff_ref),
    }
    return "HO-" + _sha256(json.dumps(material, sort_keys=True, separators=(",", ":")))[:24]


def issue_scope(handoff):
    criteria = [_string(item) for item in handoff.get("acceptance_criteria") or []]
    return {
        "acceptance_criteria_count": len(criteria),
        "acceptance_criteria_sha256": _sha256(json.dumps(criteria, ensure_ascii=False, separators=(",", ":"))),
    }


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _common_handoffs(root):
    for path in sorted((Path(root) / "docs").glob("*common-handoff*.json")):
        try:
            payload = _read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            yield path, payload


def _issue_bound_runs(state_dir, repository, issue_number):
    matches = []
    for path in sorted(Path(state_dir).glob("production-v1-run-*-state.json")):
        try:
            run = _read_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            raise LineageError(LINEAGE_AMBIGUOUS, f"run state {path.name} is unreadable ({exc.__class__.__name__})") from exc
        if not isinstance(run, dict):
            continue
        identities = run.get("external_identities") if isinstance(run.get("external_identities"), dict) else {}
        bound_repository = identities.get("repository") or run.get("repository")
        if bound_repository == repository and _int_or_none(identities.get("github_issue_number")) == int(issue_number):
            matches.append((path, run))
    return matches


def _require_same(label, expected, observed, *, code=LINEAGE_CONFLICT):
    if expected and observed and expected != observed:
        raise LineageError(code, f"{label} mismatch: lineage has {expected!r}, completion evidence has {observed!r}")


def _lineage_from_run(root, run_path, run, *, repository, issue_number, pull_request_number, traceability):
    identities = run.get("external_identities") if isinstance(run.get("external_identities"), dict) else {}
    _require_same("source_run", run.get("run_id"), _string(traceability.get("source_run")))
    _require_same("work_item_id", run.get("work_item_id"), _string(traceability.get("work_item_id")))
    _require_same("product_id", run.get("product_id"), _string(traceability.get("product_id")))
    _require_same("proposal_id", run.get("proposal_id"), _string(traceability.get("proposal_id")))
    recorded_pr = _int_or_none(identities.get("pull_request_number"))
    observed_pr = _int_or_none(pull_request_number)
    if recorded_pr and observed_pr and recorded_pr != observed_pr:
        raise LineageError(LINEAGE_CONFLICT, f"pull request mismatch: run {run['run_id']} has #{recorded_pr}, completion has #{observed_pr}")
    handoff_ref = _string((run.get("artifact_refs") or {}).get("common_handoff"))
    if not handoff_ref:
        raise LineageError(LINEAGE_HANDOFF_MISSING, f"run {run['run_id']} records no Common Handoff artifact")
    state_dir = Path(run_path).parent
    try:
        handoff_path = resolve_artifact_ref(handoff_ref, root=root, state_dir=state_dir)
        handoff = _read_json(handoff_path)
    except (OSError, json.JSONDecodeError, RuntimeStateError) as exc:
        raise LineageError(LINEAGE_HANDOFF_MISSING, f"Common Handoff {handoff_ref} for run {run['run_id']} is unavailable") from exc
    if not isinstance(handoff, dict):
        raise LineageError(LINEAGE_HANDOFF_MISSING, f"Common Handoff {handoff_ref} is malformed")
    _require_same("handoff work_item_id", run.get("work_item_id"), _string(handoff.get("work_item_id")))
    _require_same("handoff product_id", run.get("product_id"), _string(handoff.get("product_id")))
    traceability_block = handoff.get("traceability") if isinstance(handoff.get("traceability"), dict) else {}
    _require_same("handoff source_run", run.get("run_id"), _string(handoff.get("source_run") or traceability_block.get("source_run")))
    parents = [
        ref
        for ref in run.get("source_artifact_refs") or []
        if isinstance(ref, str) and ref.endswith("common-handoff.json") and ref != handoff_ref
    ]
    return {
        "schema_version": LINEAGE_SCHEMA_VERSION,
        "lineage_source": LINEAGE_FROM_RUN,
        "run_id": run.get("run_id"),
        "run_state": Path(run_path).name,
        "product_id": run.get("product_id"),
        "proposal_id": run.get("proposal_id"),
        "work_item_id": run.get("work_item_id"),
        "repository": repository,
        "handoff_ref": handoff_ref,
        "handoff_id": handoff_identity(handoff, handoff_ref),
        "issue_scope": issue_scope(handoff),
        "parent_handoff_refs": sorted(set(parents)),
        "github_issue_number": int(issue_number),
        "github_issue_url": identities.get("github_issue_url"),
        "github_pr_number": observed_pr or recorded_pr,
        "source_artifact_refs": [ref for ref in run.get("source_artifact_refs") or [] if isinstance(ref, str)],
        "run_lineage": run.get("lineage") if isinstance(run.get("lineage"), dict) else None,
        "state_dir": str(state_dir),
        "handoff_path": handoff_path,
        "handoff": handoff,
    }


def _legacy_lineage(root, *, repository, issue_number, traceability):
    product_id = _string(traceability.get("product_id"))
    candidates = [
        (path, payload)
        for path, payload in _common_handoffs(root)
        if (not product_id or _string(payload.get("product_id")) == product_id)
        and (not _string(payload.get("repository")) or _string(payload.get("repository")) == repository)
    ]
    for source, field in ((LINEAGE_LEGACY_WORK_ITEM, "work_item_id"), (LINEAGE_LEGACY_PROPOSAL, "proposal_id")):
        wanted = _string(traceability.get(field))
        if not wanted:
            continue
        matches = [(path, payload) for path, payload in candidates if _string(payload.get(field)) == wanted]
        if len(matches) > 1:
            names = ", ".join(path.name for path, _payload in matches)
            raise LineageError(LEGACY_LINEAGE_AMBIGUOUS, f"{len(matches)} Common Handoffs share {field} {wanted!r} ({names})")
        if matches:
            path, payload = matches[0]
            handoff_ref = str(path.relative_to(Path(root)))
            return {
                "schema_version": LINEAGE_SCHEMA_VERSION,
                "lineage_source": source,
                "run_id": None,
                "run_state": None,
                "product_id": _string(payload.get("product_id")) or product_id,
                "proposal_id": _string(payload.get("proposal_id")) or _string(traceability.get("proposal_id")) or None,
                "work_item_id": _string(payload.get("work_item_id")),
                "repository": repository,
                "handoff_ref": handoff_ref,
                "handoff_id": handoff_identity(payload, handoff_ref),
                "issue_scope": issue_scope(payload),
                "parent_handoff_refs": [],
                "github_issue_number": int(issue_number),
                "github_issue_url": None,
                "github_pr_number": None,
                "handoff_path": path,
                "handoff": payload,
            }
    raise LineageError(
        LEGACY_LINEAGE_AMBIGUOUS,
        f"no run state, external identity, work item or proposal evidence binds {repository}#{issue_number} to a Common Handoff",
    )


def resolve_completion_lineage(*, root, state_dir, repository, issue_number, pull_request_number=None, traceability=None):
    """Resolve completed Issue -> run -> work item -> Common Handoff -> product/proposal.

    Run state with explicit external identities is authoritative.  Without a run, legacy
    evidence is reconciled from an explicit work item, then an explicit proposal id; GitHub
    traceability alone never suffices.  Ambiguity fails closed; titles are never used.
    """
    traceability = traceability or {}
    runs = _issue_bound_runs(state_dir, repository, issue_number) if state_dir is not None else []
    if len(runs) > 1:
        names = ", ".join(str(run.get("run_id")) for _path, run in runs)
        raise LineageError(LINEAGE_AMBIGUOUS, f"{len(runs)} runs bind {repository}#{issue_number} ({names})")
    if runs:
        run_path, run = runs[0]
        return _lineage_from_run(
            root,
            run_path,
            run,
            repository=repository,
            issue_number=issue_number,
            pull_request_number=pull_request_number,
            traceability=traceability,
        )
    return _legacy_lineage(root, repository=repository, issue_number=issue_number, traceability=traceability)


def lineage_summary(lineage):
    hidden = {"handoff", "handoff_path", "source_artifact_refs", "run_lineage", "state_dir"}
    return {key: value for key, value in lineage.items() if key not in hidden}


def _parent_handoff(root, lineage):
    parents = lineage.get("parent_handoff_refs") or []
    if len(parents) > 1:
        raise LineageError(LINEAGE_AMBIGUOUS, f"run {lineage['run_id']} derives from {len(parents)} Common Handoffs ({', '.join(parents)})")
    if not parents:
        raise LineageError(LINEAGE_HANDOFF_MISSING, f"run {lineage['run_id']} records no parent Common Handoff")
    try:
        path = resolve_artifact_ref(parents[0], root=root, state_dir=lineage.get("state_dir"))
        payload = _read_json(path)
    except (OSError, json.JSONDecodeError, RuntimeStateError) as exc:
        raise LineageError(LINEAGE_HANDOFF_MISSING, f"parent Common Handoff {parents[0]} is unavailable") from exc
    if not isinstance(payload, dict):
        raise LineageError(LINEAGE_HANDOFF_MISSING, f"parent Common Handoff {parents[0]} is malformed")
    _require_same("parent handoff product_id", lineage.get("product_id"), _string(payload.get("product_id")))
    return path, payload


def find_product_foundation_handoff(*, root, product_id, repository=None):
    """Resolve the product-level Common Handoff (not a -NEXT- slice handoff) for legacy lineage.

    Exactly one foundation handoff must converge; otherwise fail closed.
    """
    matches = []
    for path, payload in _common_handoffs(root):
        if _string(payload.get("product_id")) != product_id:
            continue
        if "-NEXT-" in _string(payload.get("work_item_id")):
            continue
        repo = _string(payload.get("repository"))
        if repository and repo and repo != repository:
            continue
        matches.append((path, payload))
    if not matches:
        raise LineageError(LINEAGE_HANDOFF_MISSING, "product foundation Common Handoff not found")
    if len(matches) > 1:
        names = ", ".join(path.name for path, _payload in matches)
        raise LineageError(LEGACY_LINEAGE_AMBIGUOUS, f"ambiguous product foundation Common Handoff ({names})")
    return matches[0]


PRODUCT_GOAL_KIND = "existing-project-product-goal"
NEXT_SLICE_SOURCE_AMBIGUOUS = "NEXT_SLICE_SOURCE_AMBIGUOUS"


def _goal_slices(goal, goal_ref):
    slices = goal.get("implementation_slices")
    if not isinstance(slices, list) or not slices:
        return None
    parsed = []
    for item in slices:
        order = item.get("order") if isinstance(item, dict) else None
        slice_id = _string(item.get("slice_id")) if isinstance(item, dict) else ""
        if not slice_id or not isinstance(order, int) or isinstance(order, bool):
            raise LineageError(NEXT_SLICE_SOURCE_AMBIGUOUS, f"{goal_ref} has an implementation slice without canonical slice_id/order")
        parsed.append({**item, "slice_id": slice_id, "order": order})
    ids = [item["slice_id"] for item in parsed]
    orders = [item["order"] for item in parsed]
    if len(set(ids)) != len(ids) or len(set(orders)) != len(orders):
        raise LineageError(NEXT_SLICE_SOURCE_AMBIGUOUS, f"{goal_ref} implementation slices repeat a slice_id or order")
    return sorted(parsed, key=lambda item: item["order"])


def resolve_goal_slice_plan(root, lineage):
    """Ordered implementation-slice plan from the run's Product Goal, or None without one.

    The completed slice is the one the run declares in ``run.lineage.slice`` (completion runs),
    or the Product Goal's ``issue_scope`` when the goal belongs to this run (``goal_id`` equals
    the run's ``proposal_id``).  The next slice is the first one ordered after it.  Missing
    lineage artifacts, several goals, or an unknown completed slice fail closed.
    """
    run_lineage = lineage.get("run_lineage") or {}
    declared = run_lineage.get("slice") if isinstance(run_lineage.get("slice"), dict) else None
    refs = list(lineage.get("source_artifact_refs") or [])
    if declared and _string(declared.get("product_goal_ref")):
        refs.append(declared["product_goal_ref"])
    goals = {}
    for ref in dict.fromkeys(refs):
        if not ref.endswith(".json") or not (ref.startswith("docs/") or is_state_ref(ref)):
            continue
        try:
            path = resolve_artifact_ref(ref, root=root, state_dir=lineage.get("state_dir"))
        except RuntimeStateError as exc:
            raise LineageError(LINEAGE_HANDOFF_MISSING, f"lineage source artifact {ref} is not a valid reference") from exc
        if not path.exists():
            raise LineageError(LINEAGE_HANDOFF_MISSING, f"lineage source artifact {ref} of run {lineage.get('run_id')} is missing")
        try:
            payload = _read_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            raise LineageError(LINEAGE_HANDOFF_MISSING, f"lineage source artifact {ref} is unreadable") from exc
        if not isinstance(payload, dict) or payload.get("artifact_kind") != PRODUCT_GOAL_KIND:
            continue
        product = payload.get("product") if isinstance(payload.get("product"), dict) else {}
        if _string(product.get("product_id")) not in {"", lineage.get("product_id")}:
            continue
        goals[ref] = payload
    if not goals:
        return None
    if len(goals) > 1:
        raise LineageError(NEXT_SLICE_SOURCE_AMBIGUOUS, f"run {lineage.get('run_id')} references {len(goals)} Product Goals ({', '.join(goals)})")
    goal_ref, goal = next(iter(goals.items()))
    slices = _goal_slices(goal, goal_ref)
    if slices is None:
        return None
    goal_id = _string(goal.get("goal_id"))
    if declared:
        if _string(declared.get("goal_id")) and _string(declared.get("goal_id")) != goal_id:
            raise LineageError(NEXT_SLICE_SOURCE_AMBIGUOUS, f"run slice belongs to goal {declared.get('goal_id')!r}, not {goal_id!r}")
        completed_id = _string(declared.get("slice_id"))
    elif goal_id and goal_id == lineage.get("proposal_id"):
        scope = goal.get("issue_scope") if isinstance(goal.get("issue_scope"), dict) else {}
        completed_id = _string(scope.get("slice_id"))
    else:
        completed_id = ""
    if not completed_id:
        raise LineageError(NEXT_SLICE_SOURCE_AMBIGUOUS, f"cannot tell which implementation slice of {goal_ref} the completed Issue implemented")
    completed = [item for item in slices if item["slice_id"] == completed_id]
    if len(completed) != 1:
        raise LineageError(NEXT_SLICE_SOURCE_AMBIGUOUS, f"completed slice {completed_id!r} is not an implementation slice of {goal_ref}")
    following = [item for item in slices if item["order"] > completed[0]["order"]]
    return {
        "goal_ref": goal_ref,
        "goal": goal,
        "completed_slice": completed[0],
        "next_slice": following[0] if following else None,
        "later_slices": following[1:],
    }


def _goal_unverified_dependencies(goal):
    unverified = []
    for item in goal.get("external_dependencies") or []:
        if isinstance(item, dict) and item.get("status") == "UNVERIFIED_EXTERNAL_DEPENDENCY" and _string(item.get("item")):
            unverified.append(f"UNVERIFIED_EXTERNAL_DEPENDENCY: {item['item'].strip()}")
        elif isinstance(item, str) and "UNVERIFIED_EXTERNAL_DEPENDENCY" in item:
            unverified.append(item.strip())
    return unverified


def generate_goal_slice_proposal(*, plan, identity, observation):
    goal = plan["goal"]
    next_slice = plan["next_slice"]
    slice_id = next_slice["slice_id"]
    name = _string(next_slice.get("name")) or slice_id
    summary = _string(next_slice.get("summary"))
    if not summary:
        raise LineageError(NEXT_SLICE_SOURCE_AMBIGUOUS, f"implementation slice {slice_id} of {plan['goal_ref']} has no summary")
    goal_title = _string(goal.get("title")) or _string(goal.get("goal_id")) or identity["product_id"]
    criterion_key = machine_token(slice_id) if machine_token(slice_id) == slice_id and len(slice_id) <= 32 else None
    if criterion_key is None:
        criterion_key = f"S{next_slice['order']}-{canonical_digest({'goal_ref': plan['goal_ref'], 'slice_id': slice_id}, 10)}"
    unverified = _goal_unverified_dependencies(goal)
    out_of_scope = [f"{item['slice_id']} {_string(item.get('name'))}".strip() for item in plan["later_slices"]]
    out_of_scope += [item.strip() for item in goal.get("out_of_scope") or [] if isinstance(item, str) and item.strip()]
    title = f"{goal_title}: {name} ({slice_id})"
    proposal = {
        "proposal_id": f"NEXT-{identity['product_id']}-{criterion_key}-{identity['issue_number']}",
        "title": title,
        "problem_opportunity": summary,
        "objective": bounded_handoff_objective(
            {
                "title": title,
                "slice": {"slice_id": slice_id, "name": name},
                "objective": f"Implement only implementation slice {slice_id} ({name}) of {goal_title}.",
            }
        ),
        "target_user": "product operator for the selected product",
        "rationale": (
            "Completion feedback selected the next ordered implementation slice of the Product Goal "
            f"after the completed slice {plan['completed_slice']['slice_id']}."
        ),
        "proposed_change": (
            f"Implement {slice_id} ({name}) only. "
            "Keep UNVERIFIED_EXTERNAL_DEPENDENCY adapters fail-closed; do not call live external APIs."
        ),
        "expected_user_value": f"The product gains the next Product Goal capability: {summary}",
        "scope_estimate": "one GitHub Issue",
        "acceptance_criteria": [
            summary,
            "Completed implementation slices remain satisfied and are not re-implemented.",
            "Later implementation slices are not started.",
            "All recorded UNVERIFIED_EXTERNAL_DEPENDENCY entries remain unverified.",
        ],
        "out_of_scope": out_of_scope,
        "completed_slice": {
            "issue_number": identity["issue_number"],
            "pull_request_number": identity["pull_request_number"],
            "merge_sha": identity["merge_sha"],
            "title": identity.get("issue_title"),
            "slice_id": plan["completed_slice"]["slice_id"],
            "acceptance_criteria": list(observation.get("completed_acceptance_criteria") or []),
        },
        "external_dependency_impact": {
            "remain_unverified": unverified,
            "may_not_promote_to_verified": True,
            "allowed_approach": "fixtures / closed-loop adapters / fail-closed boundaries",
        },
        "risks": [
            "Scope creep into a later implementation slice",
            "Accidentally treating unverified dependencies as verified",
        ],
        "dependencies": unverified,
        "evidence": [
            f"Issue #{identity['issue_number']} agent:done",
            f"PR #{identity['pull_request_number']} MERGED {identity['merge_sha']}",
            plan["goal_ref"],
        ],
        "priority_signal": "next-ordered-implementation-slice",
        "source_ac_id": slice_id,
        "criterion_key": criterion_key,
        "source_criterion": {
            "criterion_key": criterion_key,
            "source": "implementation_slice",
            "ordinal": next_slice["order"],
            "handoff_id": None,
            "handoff_ref": plan["goal_ref"],
        },
        "slice": {
            "slice_id": slice_id,
            "order": next_slice["order"],
            "name": name,
            "goal_id": _string(goal.get("goal_id")) or None,
            "product_goal_ref": plan["goal_ref"],
        },
        "remaining_acceptance_criteria_count": len(plan["later_slices"]) + 1,
    }
    return proposal


def evaluate_completion_semantics(*, handoff, observation, identity, exclusions=None):
    """Classify remaining-AC=0 without treating it as a blind error.

    Returns one of:
    - next_slice
    - product_complete
    - dependency_blocked
    - missing_next_slice_error
    """
    exclusions = set(exclusions or [])
    handoff_acs = [criterion_text(item) for item in (handoff.get("acceptance_criteria") or []) if criterion_text(item)]
    if not handoff_acs:
        return {
            "semantic": "missing_next_slice_error",
            "reason": "Common Handoff has no acceptance criteria for next slice",
            "remaining_acceptance_criteria": [],
            "remaining_acceptance_criteria_count": 0,
        }
    completed = {_normalize_ac(item) for item in observation.get("completed_acceptance_criteria") or []}
    remaining = []
    for item in handoff_acs:
        key = _normalize_ac(item)
        ac_id = item.split(":", 1)[0].strip()
        if key in completed or ac_id in exclusions or key in exclusions:
            continue
        remaining.append(item)
    deps = [item for item in (handoff.get("dependencies") or []) if isinstance(item, str)]
    unverified = [item for item in deps if "UNVERIFIED_EXTERNAL_DEPENDENCY" in item]
    if remaining:
        return {
            "semantic": "next_slice",
            "reason": "remaining product acceptance criteria exist",
            "remaining_acceptance_criteria": remaining,
            "remaining_acceptance_criteria_count": len(remaining),
            "unverified_external_dependencies": unverified,
        }
    if unverified:
        return {
            "semantic": "dependency_blocked",
            "reason": "all product acceptance criteria completed but unverified external dependencies remain",
            "remaining_acceptance_criteria": [],
            "remaining_acceptance_criteria_count": 0,
            "unverified_external_dependencies": unverified,
        }
    return {
        "semantic": "product_complete",
        "reason": "all product acceptance criteria completed",
        "remaining_acceptance_criteria": [],
        "remaining_acceptance_criteria_count": 0,
        "unverified_external_dependencies": [],
    }


def _goal_slice_resolution(root, lineage, plan, *, identity, observation):
    if len(lineage.get("parent_handoff_refs") or []) == 1:
        handoff_path, handoff = _parent_handoff(root, lineage)
    else:
        handoff_path, handoff = lineage["handoff_path"], lineage["handoff"]
    semantics = {
        "completed_slice_id": plan["completed_slice"]["slice_id"],
        "next_slice_id": plan["next_slice"]["slice_id"] if plan["next_slice"] else None,
        "product_goal_ref": plan["goal_ref"],
        "remaining_acceptance_criteria_count": len(plan["later_slices"]) + (1 if plan["next_slice"] else 0),
    }
    if plan["next_slice"] is None:
        unverified = _goal_unverified_dependencies(plan["goal"])
        semantic = "dependency_blocked" if unverified else "product_complete"
        semantics.update(
            {
                "semantic": semantic,
                "reason": "all Product Goal implementation slices completed",
                "unverified_external_dependencies": unverified,
            }
        )
        return {
            "handoff_path": handoff_path,
            "handoff": handoff,
            "proposal": None,
            "semantic": semantic,
            "handoff_scope": "product_goal_slice",
            "completion_semantics": semantics,
        }
    semantics.update({"semantic": "next_slice", "reason": "next ordered Product Goal implementation slice"})
    return {
        "handoff_path": handoff_path,
        "handoff": handoff,
        "proposal": generate_goal_slice_proposal(plan=plan, identity=identity, observation=observation),
        "semantic": "next_slice",
        "handoff_scope": "product_goal_slice",
        "completion_semantics": semantics,
        "lineage": lineage_summary(lineage),
    }


def resolve_handoff_and_next_slice(*, root, identity, observation, repository, lineage=None):
    """Bind handoff for next slice; fall back to the parent handoff when slice ACs are exhausted.

    ``lineage`` comes from ``resolve_completion_lineage``; without it only legacy (run-less)
    evidence is used.
    """
    if lineage is None:
        lineage = resolve_completion_lineage(
            root=root,
            state_dir=None,
            repository=repository,
            issue_number=identity["issue_number"],
            pull_request_number=identity.get("pull_request_number"),
            traceability={
                "product_id": identity.get("product_id"),
                "work_item_id": identity.get("work_item_id"),
                "source_run": identity.get("source_run"),
            },
        )
    handoff_path, handoff = lineage["handoff_path"], lineage["handoff"]
    try:
        proposal = generate_next_slice(
            handoff=handoff, observation=observation, identity=identity, handoff_ref=lineage["handoff_ref"]
        )
        return {
            "handoff_path": handoff_path,
            "handoff": handoff,
            "proposal": proposal,
            "semantic": "next_slice",
            "handoff_scope": "work_item",
            "lineage": lineage_summary(lineage),
        }
    except CompletionFeedbackError as exc:
        if "no remaining acceptance criteria" not in str(exc):
            raise
    if lineage["lineage_source"] == LINEAGE_FROM_RUN:
        plan = resolve_goal_slice_plan(root, lineage)
        if plan is not None:
            return _goal_slice_resolution(root, lineage, plan, identity=identity, observation=observation)
        foundation_path, foundation = _parent_handoff(root, lineage)
    else:
        foundation_path, foundation = find_product_foundation_handoff(
            root=root,
            product_id=identity["product_id"],
            repository=repository,
        )
    semantics = evaluate_completion_semantics(
        handoff=foundation,
        observation=observation,
        identity=identity,
    )
    if semantics["semantic"] == "next_slice":
        proposal = generate_next_slice(
            handoff=foundation,
            observation=observation,
            identity=identity,
            handoff_ref=artifact_ref_for_path(foundation_path, root=root, state_dir=lineage.get("state_dir")),
        )
        return {
            "handoff_path": foundation_path,
            "handoff": foundation,
            "proposal": proposal,
            "semantic": "next_slice",
            "handoff_scope": "product_foundation",
            "completion_semantics": semantics,
        }
    return {
        "handoff_path": foundation_path,
        "handoff": foundation,
        "proposal": None,
        "semantic": semantics["semantic"],
        "handoff_scope": "product_foundation",
        "completion_semantics": semantics,
    }


def observe_completion(
    *,
    repository,
    issue_number,
    state_root=DEFAULT_KIT_STATE_ROOT,
    root=ROOT,
    runner=subprocess.run,
):
    issue = load_github_issue(repository, issue_number, runner=runner)
    claim = load_kit_write_claim(state_root=state_root, repository=repository, issue_number=issue_number)
    agent_labels = [label for label in issue["labels"] if label.startswith("agent:")]
    pull_request_number = None
    if isinstance(claim, dict):
        pull_request_number = claim.get("pullRequestNumber")
    pr = None
    if pull_request_number:
        pr = load_github_pull_request(repository, pull_request_number, runner=runner)
    trace = parse_issue_traceability(issue["body"])
    completed_acs = parse_issue_acceptance_criteria(issue["body"])
    return {
        "repository": repository,
        "issue": issue,
        "agent_labels": agent_labels,
        "write_claim": claim,
        "pull_request": pr,
        "traceability": trace,
        "completed_acceptance_criteria": completed_acs,
        "observed_at": _now_iso(),
    }


def completion_feedback_eligible(observation):
    reasons = []
    issue = observation.get("issue") or {}
    claim = observation.get("write_claim")
    pr = observation.get("pull_request")
    labels = observation.get("agent_labels") or []
    if issue.get("state") not in {"OPEN", "open"}:
        reasons.append("issue-not-open")
    if labels != ["agent:done"]:
        reasons.append("issue-not-agent-done")
    if not isinstance(claim, dict) or claim.get("state") != "merged":
        reasons.append("write-claim-not-merged")
    if not isinstance(pr, dict) or pr.get("state") != "MERGED":
        reasons.append("pull-request-not-merged")
    if isinstance(pr, dict) and not _string(pr.get("merge_sha")):
        reasons.append("merge-sha-missing")
    if not _verification_evidence_present(claim if isinstance(claim, dict) else None):
        reasons.append("verification-evidence-missing")
    elif _verification_failed(claim if isinstance(claim, dict) else None):
        reasons.append("verification-failed")
    if not (observation.get("traceability") or {}).get("product_id"):
        reasons.append("product-identity-missing")
    if not (observation.get("traceability") or {}).get("work_item_id"):
        reasons.append("work-item-identity-missing")
    if not observation.get("completed_acceptance_criteria"):
        reasons.append("completed-acceptance-criteria-missing")
    return {"eligible": not reasons, "reasons": reasons}


def _verification_evidence_present(claim):
    if not isinstance(claim, dict):
        return False
    checkpoint = _string(claim.get("verificationCheckpoint")).lower()
    if checkpoint in {"passed", "pass", "ok"}:
        return True
    result = claim.get("verificationResult") or claim.get("verification")
    if isinstance(result, str) and result.strip().upper() in {"PASS", "PASSED", "OK"}:
        return True
    if isinstance(result, dict) and _string(result.get("status")).upper() in {"PASS", "PASSED", "OK"}:
        return True
    quality = claim.get("qualityGateResult")
    if isinstance(quality, str) and quality.strip().upper() in {"PASS", "PASSED", "OK"}:
        return True
    return False


def _verification_failed(claim):
    if not isinstance(claim, dict):
        return True
    checkpoint = _string(claim.get("verificationCheckpoint")).lower()
    if checkpoint in {"failed", "fail"}:
        return True
    result = claim.get("verificationResult") or claim.get("verification")
    if isinstance(result, str) and result.strip().upper() in {"FAIL", "FAILED"}:
        return True
    if isinstance(result, dict) and _string(result.get("status")).upper() in {"FAIL", "FAILED"}:
        return True
    quality = claim.get("qualityGateResult")
    if isinstance(quality, str) and quality.strip().upper() in {"FAIL", "FAILED"}:
        return True
    return False


def completion_identity(observation):
    issue = observation["issue"]
    pr = observation["pull_request"]
    claim = observation["write_claim"]
    trace = observation["traceability"]
    return {
        "product_id": trace["product_id"],
        "repository": observation["repository"],
        "issue_number": issue["number"],
        "issue_title": issue.get("title"),
        "pull_request_number": pr["number"],
        "merge_sha": pr["merge_sha"],
        "work_item_id": trace["work_item_id"],
        "source_run": trace.get("source_run"),
        "write_claim_run_id": claim.get("runId") if isinstance(claim, dict) else None,
        "completion_key": _sha256(
            "|".join(
                [
                    observation["repository"],
                    str(issue["number"]),
                    str(pr["number"]),
                    pr["merge_sha"],
                    trace["product_id"],
                    trace["work_item_id"],
                ]
            )
        ),
    }


def load_consumption_ledger(path):
    path = Path(path)
    if not path.exists():
        return {"schema_version": 1, "consumptions": []}
    payload = _read_json(path)
    if not isinstance(payload, dict) or not isinstance(payload.get("consumptions"), list):
        raise CompletionFeedbackError("invalid completion consumption ledger")
    return payload


def consumption_status(ledger, identity):
    for item in ledger.get("consumptions") or []:
        if item.get("completion_key") == identity["completion_key"]:
            return {"consumed": True, "record": item}
        if (
            item.get("repository") == identity["repository"]
            and item.get("issue_number") == identity["issue_number"]
            and item.get("pull_request_number") == identity["pull_request_number"]
            and item.get("merge_sha") == identity["merge_sha"]
        ):
            return {"consumed": True, "record": item}
    return {"consumed": False, "record": None}


def earlier_feedback_decision(state_dir, source_run):
    """Return a decision already recorded against this completion's deterministic run id.

    The consumption ledger lives beside run state and can be lost; decisions recorded against the
    run id survive in the decision logs and prove the completion was already fed back.
    """
    for name, owner_key in ((ISSUE_READY_DECISION_LOG, "run_id"), (PRODUCT_DECISION_LOG, "source_run")):
        path = Path(state_dir) / name
        if not path.exists():
            continue
        try:
            log = _read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        for item in log if isinstance(log, list) else []:
            if isinstance(item, dict) and item.get(owner_key) == source_run and item.get("decision_id"):
                proposal = item.get("proposal") if isinstance(item.get("proposal"), dict) else {}
                return {
                    "decision_id": item["decision_id"],
                    "proposal_id": item.get("proposal_id") or proposal.get("proposal_id"),
                    "source": name,
                }
    return None


def record_consumption(ledger_path, identity, *, feedback_artifact, next_slice_proposal_id, decision_id):
    ledger = load_consumption_ledger(ledger_path)
    status = consumption_status(ledger, identity)
    if status["consumed"]:
        return {"status": "already-consumed", "record": status["record"], "ledger": ledger}
    record = {
        "completion_key": identity["completion_key"],
        "product_id": identity["product_id"],
        "repository": identity["repository"],
        "issue_number": identity["issue_number"],
        "pull_request_number": identity["pull_request_number"],
        "merge_sha": identity["merge_sha"],
        "work_item_id": identity["work_item_id"],
        "write_claim_run_id": identity.get("write_claim_run_id"),
        "feedback_artifact": feedback_artifact,
        "next_slice_proposal_id": next_slice_proposal_id,
        "decision_id": decision_id,
        "consumed_at": _now_iso(),
    }
    ledger["consumptions"].append(record)
    _atomic_json(ledger_path, ledger)
    return {"status": "consumed", "record": record, "ledger": ledger}


def build_completion_outcome(observation, identity, *, source_ref):
    claim = observation["write_claim"] or {}
    issue = observation["issue"]
    pr = observation["pull_request"]
    outcome = {
        "schema_version": 1,
        "outcome_id": f"m9:completion:{identity['completion_key'][:24]}",
        "source_system": "idea-foundry",
        "source_run": _string(identity.get("source_run")) or f"completion:{identity['repository']}#{identity['issue_number']}",
        "request_type": "existing-project",
        "work_item_id": identity["work_item_id"],
        "product_id": identity["product_id"],
        "candidate_id": identity["product_id"],
        "proposal_id": None,
        "repository": identity["repository"],
        "github_issue": {
            "number": issue["number"],
            "title": issue.get("title"),
            "state": issue.get("state"),
            "terminal_label": "agent:done",
        },
        "pull_request": {
            "number": pr["number"],
            "state": pr["state"],
            "merge_sha": pr["merge_sha"],
            "merged_at": pr.get("merged_at"),
        },
        "agent_done": {"observed": True},
        "lifecycle_state": "agent_done",
        "signals": {
            "pull_request_merged": {
                "type": "pull_request_merged",
                "value": True,
                "meaning": "Implementation PR merged; technical completion evidence, not business success.",
                "source_ref": source_ref,
            },
            "implementation_terminal_agent_done": {
                "type": "implementation_terminal_agent_done",
                "value": True,
                "meaning": "koki-agent-kit terminal agent:done was observed.",
                "source_ref": source_ref,
            },
        },
        "decision_refs": [],
        "verification": (
            claim.get("verificationResult")
            or claim.get("verification")
            or claim.get("verificationCheckpoint")
            or "observed_through_koki_agent_kit"
        ),
        "quality_gate": claim.get("qualityGateResult") or claim.get("verificationCheckpoint") or "observed_through_koki_agent_kit",
        "observed_at": pr.get("merged_at") or _now_iso(),
        "traceability": {
            "product_id": identity["product_id"],
            "work_item_id": identity["work_item_id"],
            "github_issue_number": issue["number"],
            "pull_request_number": pr["number"],
            "merge_sha": pr["merge_sha"],
            "write_claim_run_id": identity.get("write_claim_run_id"),
        },
        "provenance": {"source_artifact": source_ref},
        "source_evidence_refs": [source_ref],
        "completed_acceptance_criteria": list(observation.get("completed_acceptance_criteria") or []),
    }
    return outcome


def _normalize_ac(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _display_excerpt(text, limit=96):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def generate_next_slice(*, handoff, observation, identity, exclusions=None, handoff_ref=""):
    exclusions = set(exclusions or [])
    handoff_acs = [item for item in (handoff.get("acceptance_criteria") or []) if criterion_text(item)]
    if not handoff_acs:
        raise CompletionFeedbackError("Common Handoff has no acceptance criteria for next slice")
    handoff_id = handoff_identity(handoff, handoff_ref)
    completed = {_normalize_ac(item) for item in observation.get("completed_acceptance_criteria") or []}
    remaining = []
    for entry in criteria_identities(handoff_acs, handoff_id=handoff_id):
        key = _normalize_ac(entry["text"])
        ac_id = entry["text"].split(":", 1)[0].strip()
        if key in completed or ac_id in exclusions or key in exclusions or entry["criterion_key"] in exclusions:
            continue
        # Foundation completion covers skeleton/contracts/gates; do not treat as satisfying product ACs.
        remaining.append(entry)
    if not remaining:
        raise CompletionFeedbackError("no remaining acceptance criteria for next slice")
    criterion = remaining[0]
    primary = criterion["text"]
    title_body = criterion["body"]
    if criterion["source"] == "label":
        ac_id = criterion["label"]
        proposal_id = f"NEXT-{identity['product_id']}-{ac_id}-{identity['issue_number']}"
        title_ref = ac_id
    else:
        ac_id = criterion["criterion_key"]
        proposal_id = f"NEXT-{identity['product_id']}-{ac_id}-{identity['issue_number']}"
        title_ref = _display_excerpt(title_body)
    deps = [item for item in (handoff.get("dependencies") or []) if isinstance(item, str)]
    unverified = [item for item in deps if "UNVERIFIED_EXTERNAL_DEPENDENCY" in item]
    proposal = {
        "proposal_id": proposal_id,
        "title": f"{handoff.get('title') or identity['product_id']}: {title_ref} closed-loop slice",
        "problem_opportunity": title_body,
        "objective": (
            f"Advance {identity['product_id']} using the completed foundation from Issue #{identity['issue_number']} "
            f"without treating external dependencies as verified."
        ),
        "target_user": "product operator for the selected product",
        "rationale": (
            "Completion feedback selected the smallest remaining Common Handoff acceptance criterion "
            "that can progress with fail-closed unverified external dependencies."
        ),
        "proposed_change": (
            f"Implement a bounded internal/fixture-backed slice for {title_ref}. "
            "Keep UNVERIFIED_EXTERNAL_DEPENDENCY adapters fail-closed; do not call live external APIs."
        ),
        "expected_user_value": f"The product gains the next measurable capability toward: {title_body}",
        "scope_estimate": "one GitHub Issue",
        "acceptance_criteria": [
            primary,
            "Completed foundation acceptance criteria remain satisfied and are not re-implemented.",
            "All recorded UNVERIFIED_EXTERNAL_DEPENDENCY entries remain unverified.",
            "Live external integrations are out of scope unless a separate dependency validation exists.",
        ],
        "completed_slice": {
            "issue_number": identity["issue_number"],
            "pull_request_number": identity["pull_request_number"],
            "merge_sha": identity["merge_sha"],
            "title": identity.get("issue_title"),
            "acceptance_criteria": list(observation.get("completed_acceptance_criteria") or []),
        },
        "external_dependency_impact": {
            "remain_unverified": unverified,
            "may_not_promote_to_verified": True,
            "allowed_approach": "fixtures / closed-loop adapters / fail-closed boundaries",
        },
        "risks": [
            "Scope creep into live external integrations",
            "Accidentally treating unverified dependencies as verified",
        ],
        "dependencies": unverified,
        "evidence": [
            f"Issue #{identity['issue_number']} agent:done",
            f"PR #{identity['pull_request_number']} MERGED {identity['merge_sha']}",
            _string(handoff.get("work_item_id")),
        ],
        "priority_signal": "next-remaining-handoff-ac",
        "source_ac_id": ac_id,
        "criterion_key": criterion["criterion_key"],
        "source_criterion": {
            "criterion_key": criterion["criterion_key"],
            "source": criterion["source"],
            "ordinal": criterion["ordinal"],
            "handoff_id": handoff_id,
            "handoff_ref": str(handoff_ref),
        },
        "remaining_acceptance_criteria_count": len(remaining),
    }
    return proposal


def build_decision_context(*, identity, handoff, proposal, source_run):
    criterion_key = proposal.get("criterion_key") or machine_token(proposal.get("source_ac_id"))
    if not criterion_key:
        raise CompletionFeedbackError("next slice proposal has no machine-safe criterion identity")
    source = proposal.get("source_criterion") if isinstance(proposal.get("source_criterion"), dict) else {}
    decision_id = build_decision_id(
        "DEC-CFB",
        identity["product_id"],
        identity["issue_number"],
        criterion_key,
        canonical={
            "kind": "completion-feedback",
            "product_id": identity["product_id"],
            "repository": identity["repository"],
            "issue_number": identity["issue_number"],
            "criterion_key": criterion_key,
            "handoff_id": source.get("handoff_id"),
        },
    )
    work_item_id = build_lineage_machine_id(
        identity["work_item_id"],
        "NEXT",
        criterion_key,
        canonical={
            "kind": "completion-feedback-work-item",
            "repository": identity["repository"],
            "product_id": identity["product_id"],
            "issue_number": identity["issue_number"],
            "pull_request_number": identity["pull_request_number"],
            "merge_sha": identity["merge_sha"],
            "source_work_item_id": identity["work_item_id"],
            "criterion_key": criterion_key,
            "handoff_id": source.get("handoff_id"),
            "handoff_ref": source.get("handoff_ref"),
        },
        max_length=120,
    )
    product_name = _string(handoff.get("title")) or identity["product_id"]
    summary = [
        product_name,
        "",
        f"Completed: Issue #{identity['issue_number']} / PR #{identity['pull_request_number']} MERGED",
        f"Merge SHA: {identity['merge_sha'][:12]}",
        "",
        "Proposed next slice:",
        proposal["title"],
        "",
        f"Objective: {proposal['objective']}",
        "",
        "Key acceptance criteria:",
        *[f"- {item}" for item in proposal["acceptance_criteria"][:4]],
        "",
        "External dependency impact:",
        "- Keep UNVERIFIED_EXTERNAL_DEPENDENCY entries unverified",
        "- Prefer fixtures / closed-loop adapters",
        "",
        "Approve to continue toward Issue Ready for this next slice.",
        "Reject to skip this candidate without creating an Issue.",
    ]
    context = {
        "decision_id": decision_id,
        "decision_type": "existing_product_improvement_selection",
        "run_id": source_run,
        "source_run": source_run,
        "work_item_id": work_item_id,
        "completed_source": {
            "issue_number": identity["issue_number"],
            "pull_request_number": identity["pull_request_number"],
            "merge_sha": identity["merge_sha"],
            "completion_key": identity["completion_key"],
        },
        "product": {"product_id": identity["product_id"], "name": product_name},
        "repository": {"full_name": identity["repository"]},
        "proposal": proposal,
        "approval_summary": summary,
        "target": {
            "track": "existing-product",
            "product_id": identity["product_id"],
            "proposal_id": proposal["proposal_id"],
            "repository": identity["repository"],
        },
    }
    return context


def completion_run_lineage(lineage, handoff_rel, proposal=None):
    """Lineage recorded on a completion run: where its next-slice handoff came from."""
    slice_ref = (proposal or {}).get("slice") if isinstance((proposal or {}).get("slice"), dict) else None
    return {
        "schema_version": LINEAGE_SCHEMA_VERSION,
        "lineage_source": lineage["lineage_source"],
        "parent_run_id": lineage["run_id"],
        "parent_handoff_ref": lineage["handoff_ref"],
        "parent_handoff_id": lineage["handoff_id"],
        "next_slice_handoff_ref": handoff_rel,
        "source_repository": lineage["repository"],
        "source_issue_number": lineage["github_issue_number"],
        "source_pull_request_number": lineage["github_pr_number"],
        "slice": slice_ref,
    }


def persist_completion_run(*, state_dir, identity, context, proposal, handoff_rel, receipt_rel, lineage=None):
    """Create/resume an existing-project Production V1 run at WAITING_PRODUCT_DECISION."""
    run_path = Path(state_dir) / (
        f"production-v1-run-completion-{identity['product_id']}-issue-{identity['issue_number']}-state.json"
    )
    if run_path.exists():
        run = load_state(run_path)
        run["run_id"] = context["source_run"]
        run["work_item_id"] = context["work_item_id"]
        run["proposal_id"] = proposal["proposal_id"]
        run["pending_decision_context"] = context
        if lineage is not None:
            run["lineage"] = completion_run_lineage(lineage, handoff_rel, proposal)
        save_state(run, run_path)
        return {"status": "updated", "path": str(run_path), "state": run["state"]}
    run = create_run(
        run_id=context["source_run"],
        run_type="existing-project",
        work_item_id=context["work_item_id"],
        repository=identity["repository"],
        product_id=identity["product_id"],
        proposal_id=proposal["proposal_id"],
        source_artifacts=[receipt_rel, handoff_rel],
    )
    run = advance_run(run)
    run["pending_decision_context"] = context
    if lineage is not None:
        run["lineage"] = completion_run_lineage(lineage, handoff_rel, proposal)
    save_state(run, run_path)
    return {"status": "created", "path": str(run_path), "state": run["state"]}


def build_prompt(context):
    decision_id = require_m8_callback_decision_id(context["decision_id"])
    text = "\n".join(context.get("approval_summary") or [])
    if not text:
        text = render_decision_prompt(context)
    return {
        "schema_version": 1,
        "run_id": context["source_run"],
        "decision_context": context,
        "callback_contract": {
            "approve": m8_callback_value("approve", decision_id),
            "reject": m8_callback_value("reject", decision_id),
            "trusted_context_source": "pending_decision_context",
        },
        "telegram": {"text": text},
        "telegram_send_state": "ready_after_persistence",
    }


def send_completion_feedback_decision(context):
    """Send the Product Decision card to the current authority transport."""
    return send_prompt_via_openclaw(
        "\n".join(context.get("approval_summary") or [render_decision_prompt(context)]),
        target=resolve_telegram_target() if telegram_target_required() else None,
        presentation=build_m8_button_presentation(context),
    )


def _decision_id_is_callback_safe(decision_id):
    try:
        require_m8_callback_decision_id(decision_id)
        return True
    except Exception:
        return False


def _supersede_product_notifications(state_dir, decision_id):
    ledger_file = Path(state_dir) / "production-v1-telegram-notification-ledger.json"
    matches = find_notifications(ledger_file, gate="product", decision_id=decision_id)
    for item in matches:
        if item.get("status") == "pending":
            mark_notification(ledger_file, item, status="superseded", terminal_reason="callback_id_repaired")
    return len(matches)



def ingest_outcome_into_m9(root, outcome):
    """Append one completion outcome to existing M9 artifacts (consume-once friendly)."""
    root = Path(root)
    outcomes_path = root / "docs" / "m9-normalized-outcomes.json"
    existing = []
    if outcomes_path.exists():
        payload = _read_json(outcomes_path)
        if isinstance(payload, list):
            existing = payload
    appended = append_outcome(existing, outcome)
    knowledge = derive_portfolio_knowledge(appended["outcomes"])
    write_m9_artifacts(
        root,
        {
            "outcomes": appended["outcomes"],
            "knowledge": knowledge,
            "new_product_learning_context": build_new_product_learning_context(knowledge),
            "existing_product_learning_context_bookshelf": build_existing_product_learning_context(
                knowledge, repository="kyamada1928/BookShelf"
            ),
        },
    )
    return appended


def run_completion_feedback_bridge(
    *,
    repository,
    issue_number,
    root=ROOT,
    state_dir=DEFAULT_STATE_DIR,
    kit_state_root=DEFAULT_KIT_STATE_ROOT,
    dry_run=True,
    send_telegram=False,
    repair_telegram=False,
    runner=subprocess.run,
    sender=None,
):
    root = Path(root)
    state_dir = resolve_state_dir(state_dir)
    hold = completion_feedback_hold(state_dir)
    if hold and not dry_run:
        return {
            "result": "held",
            "observation": {"repository": repository, "issue_number": issue_number},
            "hold": {"reason": hold.get("reason"), "held_at": hold.get("held_at")},
            "telegram": {"status": "not_applicable"},
        }
    observation = observe_completion(
        repository=repository,
        issue_number=issue_number,
        state_root=kit_state_root,
        root=root,
        runner=runner,
    )
    eligibility = completion_feedback_eligible(observation)
    if not eligibility["eligible"]:
        return {
            "result": "not-eligible",
            "eligibility": eligibility,
            "observation": {
                "repository": repository,
                "issue_number": issue_number,
                "labels": observation.get("agent_labels"),
                "claim_state": (observation.get("write_claim") or {}).get("state"),
                "pr_state": (observation.get("pull_request") or {}).get("state"),
            },
        }

    identity = completion_identity(observation)
    ledger_path = state_dir / DEFAULT_CONSUMPTION_LEDGER
    ledger = load_consumption_ledger(ledger_path)
    consumed = consumption_status(ledger, identity)
    # Keep run_id short enough for later pv1:issue:*:{run_id} Telegram callbacks (64-byte budget).
    source_run = build_lineage_machine_id(
        "cfb",
        identity["product_id"],
        f"i{identity['issue_number']}",
        canonical={
            "kind": "completion-feedback-run",
            "repository": identity["repository"],
            "product_id": identity["product_id"],
            "issue_number": identity["issue_number"],
            "pull_request_number": identity["pull_request_number"],
            "merge_sha": identity["merge_sha"],
            "work_item_id": identity["work_item_id"],
        },
        max_length=64,
    )
    if not consumed["consumed"]:
        earlier = earlier_feedback_decision(state_dir, source_run)
        if earlier:
            result = {
                "result": "already-handled",
                "eligibility": eligibility,
                "identity": identity,
                "decision": {"decision_id": earlier["decision_id"], "status": "already-recorded", "source": earlier["source"]},
                "telegram": {"status": "not_applicable"},
            }
            if not dry_run:
                consumption = record_consumption(
                    ledger_path,
                    identity,
                    feedback_artifact=None,
                    next_slice_proposal_id=earlier.get("proposal_id"),
                    decision_id=earlier["decision_id"],
                )
                result["consumption"] = {"status": consumption["status"]}
            return result
    old_decision_id = (consumed.get("record") or {}).get("decision_id") if consumed["consumed"] else None
    needs_callback_repair = bool(
        repair_telegram
        and send_telegram
        and consumed["consumed"]
        and old_decision_id
        and not _decision_id_is_callback_safe(old_decision_id)
    )
    if consumed["consumed"] and send_telegram and not needs_callback_repair:
        existing = find_notifications(
            state_dir / "production-v1-telegram-notification-ledger.json",
            gate="product",
            decision_id=old_decision_id,
        )
        if existing:
            return {
                "result": "already-consumed",
                "eligibility": eligibility,
                "identity": identity,
                "record": consumed["record"],
                "telegram": {
                    "status": "already_sent",
                    "message_id": (existing[-1].get("telegram") or {}).get("message_id"),
                },
            }

    lineage = resolve_completion_lineage(
        root=root,
        state_dir=state_dir,
        repository=repository,
        issue_number=identity["issue_number"],
        pull_request_number=identity["pull_request_number"],
        traceability=observation.get("traceability"),
    )
    identity["lineage"] = {
        "lineage_source": lineage["lineage_source"],
        "run_id": lineage["run_id"],
        "handoff_id": lineage["handoff_id"],
        "handoff_ref": lineage["handoff_ref"],
    }
    resolved = resolve_handoff_and_next_slice(
        root=root,
        identity=identity,
        observation=observation,
        repository=repository,
        lineage=lineage,
    )
    if resolved["semantic"] != "next_slice":
        return {
            "result": resolved["semantic"],
            "eligibility": eligibility,
            "identity": identity,
            "completion_semantics": resolved.get("completion_semantics")
            or {
                "semantic": resolved["semantic"],
                "remaining_acceptance_criteria_count": 0,
            },
            "handoff_artifact": artifact_ref_for_path(resolved["handoff_path"], root=root, state_dir=state_dir),
            "handoff_scope": resolved.get("handoff_scope"),
            "telegram": {"status": "not_applicable"},
            "decision": {"status": "terminal"},
        }
    handoff_path = resolved["handoff_path"]
    handoff = resolved["handoff"]
    proposal = resolved["proposal"]
    context = build_decision_context(identity=identity, handoff=handoff, proposal=proposal, source_run=source_run)
    prompt = build_prompt(context)

    # Duplicate Telegram guard by decision_id even before consumption (retry-safe).
    prior_notifications = find_notifications(
        state_dir / "production-v1-telegram-notification-ledger.json",
        gate="product",
        decision_id=context["decision_id"],
    )
    if send_telegram and prior_notifications and not needs_callback_repair:
        return {
            "result": "already-consumed",
            "eligibility": eligibility,
            "identity": identity,
            "decision": {
                "decision_id": context["decision_id"],
                "decision_type": context["decision_type"],
                "status": "pending",
            },
            "telegram": {
                "status": "already_sent",
                "message_id": (prior_notifications[-1].get("telegram") or {}).get("message_id"),
            },
            "next_slice": proposal,
        }

    receipt = {
        "schema_version": 1,
        "artifact_type": "completion_feedback_receipt",
        "created_at": _now_iso(),
        "identity": identity,
        "eligibility": eligibility,
        "handoff_artifact": artifact_ref_for_path(handoff_path, root=root, state_dir=state_dir),
        "lineage": lineage_summary(lineage),
        "completed_acceptance_criteria": observation.get("completed_acceptance_criteria"),
        "remaining_external_dependencies": proposal["external_dependency_impact"]["remain_unverified"],
        "next_slice": proposal,
        "decision_id": context["decision_id"],
        "dry_run": dry_run,
        "repaired_from_decision_id": old_decision_id if needs_callback_repair else None,
    }
    receipt_name = completion_receipt_name(identity["product_id"], identity["issue_number"])
    receipt_ref = state_ref(receipt_name)
    receipt_error = completion_receipt_error(receipt_name, receipt)
    if receipt_error:
        raise CompletionFeedbackError(f"completion receipt is invalid: {receipt_error}")
    outcome = build_completion_outcome(observation, identity, source_ref=receipt_ref)

    result = {
        "result": "dry-run" if dry_run else "prepared",
        "eligibility": {"eligible": True, "reasons": []},
        "identity": identity,
        "feedback": {"outcome_id": outcome["outcome_id"], "status": "pending"},
        "next_slice": proposal,
        "decision": {
            "decision_id": context["decision_id"],
            "decision_type": context["decision_type"],
            "status": "preview" if dry_run else "pending",
        },
        "telegram": {"status": "dry_run_not_sent"},
        "receipt_path": receipt_ref,
        "prompt_preview": prompt["telegram"]["text"],
    }

    if dry_run:
        return result

    if needs_callback_repair and old_decision_id:
        _supersede_product_notifications(state_dir, old_decision_id)

    _atomic_json(state_dir / receipt_name, receipt)
    if not consumed["consumed"]:
        m9 = ingest_outcome_into_m9(root, outcome)
        result["feedback"] = {"outcome_id": outcome["outcome_id"], "status": m9["status"]}
    else:
        result["feedback"] = {
            "outcome_id": outcome["outcome_id"],
            "status": "already-consumed",
            "repaired": needs_callback_repair,
        }

    handoff_rel = artifact_ref_for_path(handoff_path, root=root, state_dir=state_dir)
    run_info = persist_completion_run(
        state_dir=state_dir,
        identity=identity,
        context=context,
        proposal=proposal,
        handoff_rel=handoff_rel,
        receipt_rel=receipt_ref,
        lineage=lineage,
    )
    result["production_v1_run"] = run_info

    context_path = state_dir / (
        f"completion-feedback-{identity['product_id']}-issue-{identity['issue_number']}-pending-decision-context.json"
    )
    shared_context_path = state_dir / DEFAULT_PENDING_CONTEXT
    prompt_path = state_dir / f"completion-feedback-{identity['product_id']}-issue-{identity['issue_number']}-product-decision-prompt.json"
    _atomic_json(context_path, context)
    _atomic_json(shared_context_path, context)
    _atomic_json(prompt_path, prompt)

    if consumed["consumed"]:
        record = consumed["record"]
        record["decision_id"] = context["decision_id"]
        record["next_slice_proposal_id"] = proposal["proposal_id"]
        record["feedback_artifact"] = receipt_ref
        record["repaired_at"] = _now_iso()
        _atomic_json(ledger_path, ledger)
        result["consumption"] = {"status": "repaired" if needs_callback_repair else "already-consumed"}
    else:
        consumption = record_consumption(
            ledger_path,
            identity,
            feedback_artifact=receipt_ref,
            next_slice_proposal_id=proposal["proposal_id"],
            decision_id=context["decision_id"],
        )
        result["consumption"] = {"status": consumption["status"]}

    if not send_telegram:
        result["telegram"] = {"status": "persisted_not_sent"}
        return result

    send = sender or send_completion_feedback_decision
    telegram = send(context)
    message_id = None
    if isinstance(telegram, dict):
        message_id = telegram.get("messageId") or telegram.get("message_id") or telegram.get("id")
    if message_id is None:
        raise CompletionFeedbackError("Telegram send result lacks durable delivery identity")
    record_telegram_notification(
        state_dir / "production-v1-telegram-notification-ledger.json",
        gate="product",
        run_id=source_run,
        decision_id=context["decision_id"],
        work_item_id=context["work_item_id"],
        proposal_id=proposal["proposal_id"],
        repository=identity["repository"],
        telegram={"message_id": str(message_id)},
        pending_context_path=str(context_path),
        delivery_reference=telegram if isinstance(telegram, dict) else None,
    )
    result["result"] = "telegram-decision-repaired" if needs_callback_repair else "telegram-decision-sent"
    result["decision"]["status"] = "pending"
    result["telegram"] = {"status": "sent", "message_id": str(message_id), "raw": telegram}
    if needs_callback_repair:
        result["repaired_from_decision_id"] = old_decision_id
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generic completion feedback bridge")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--state-dir", help="runtime state dir; defaults to the canonical state root")
    parser.add_argument("--kit-state-root", default=str(DEFAULT_KIT_STATE_ROOT))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument(
        "--repair-telegram",
        action="store_true",
        help="Resend once when a prior decision_id is not Telegram-callback-safe",
    )
    args = parser.parse_args(argv)
    if args.send_telegram and args.dry_run:
        raise SystemExit("cannot combine --dry-run with --send-telegram")
    if args.repair_telegram and not args.send_telegram:
        raise SystemExit("--repair-telegram requires --send-telegram")
    # Default dry-run. --send-telegram persists artifacts and sends once.
    dry_run = not args.send_telegram
    if args.dry_run:
        dry_run = True
    try:
        result = run_completion_feedback_bridge(
            repository=args.repository,
            issue_number=args.issue,
            root=args.root,
            state_dir=resolve_state_dir(args.state_dir) if dry_run else prepare_runtime_state(args.state_dir),
            kit_state_root=args.kit_state_root,
            dry_run=dry_run,
            send_telegram=args.send_telegram,
            repair_telegram=args.repair_telegram,
        )
    except LineageError as exc:
        blocked = {
            "result": "BLOCKED",
            "reason_code": exc.code,
            "evidence": str(exc),
            "repository": args.repository,
            "issue_number": args.issue,
        }
        print(json.dumps(blocked, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    ok = result.get("result") in {
        "dry-run",
        "prepared",
        "telegram-decision-sent",
        "telegram-decision-repaired",
        "already-consumed",
        "persisted_not_sent",
        "held",
        "not-eligible",
        "product_complete",
        "dependency_blocked",
        "missing_next_slice_error",
    } or result.get("eligibility", {}).get("eligible") is False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
