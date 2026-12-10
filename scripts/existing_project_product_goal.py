"""Carry an explicit existing-project Product Goal objective onto its run."""

import copy
import json
from pathlib import Path


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _proposal(run):
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    return context, proposal


def _load_json(path):
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _string_list(value):
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _product_id(run):
    if _text(run.get("product_id")):
        return _text(run.get("product_id"))
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    product = context.get("product") if isinstance(context.get("product"), dict) else {}
    return _text(product.get("product_id"))


def _artifact_fields(root, run, proposal):
    docs = Path(root) / "docs"
    if not docs.is_dir():
        return {}
    proposal_id = _text(proposal.get("proposal_id")) or _text(run.get("proposal_id"))
    product_id = _product_id(run)
    work_item_id = _text(run.get("work_item_id"))
    fields = {}
    for path in sorted(docs.glob("*.json")):
        payload = _load_json(path)
        if not payload:
            continue
        relative = f"docs/{path.name}"
        goal = payload.get("artifact_kind") == "existing-project-product-goal" and _text(payload.get("goal_id")) == proposal_id
        if goal:
            product = payload.get("product") if isinstance(payload.get("product"), dict) else {}
            if product_id and _text(product.get("product_id")) not in {"", product_id}:
                continue
        handoff = (
            payload.get("request_type") == "existing-project"
            and _text(payload.get("proposal_id")) == proposal_id
            and _text(payload.get("work_item_id")) == work_item_id
        )
        if not goal and not handoff:
            continue
        objective = _text(payload.get("objective"))
        if objective and (goal or "objective" not in fields):
            if goal and fields.get("objective_from_goal"):
                return {}
            if not goal and "objective" in fields and not fields.get("objective_from_goal"):
                return {}
            if goal or "objective" not in fields:
                fields["objective"] = objective
                fields["objective_ref"] = relative
                fields["objective_from_goal"] = goal
        for key in ("risks", "dependencies"):
            values = _string_list(payload.get(key))
            if not values:
                continue
            if key in fields:
                return {}
            fields[key] = values
            fields[f"{key}_ref"] = relative
    return fields


def ensure_existing_project_proposal_objective(run, *, root):
    """Fill missing proposal fields from the Product Goal or Common Handoff.

    An objective already stored on the run is left unchanged, including for
    ordinary Production V1 proposals that never came from a Product Goal artifact.
    Risks and dependencies are filled only when the proposal does not already
    list them, because the Common Handoff schema requires risks.
    """
    run = copy.deepcopy(run)
    _context, proposal = _proposal(run)
    needs_objective = not (_text(proposal.get("objective")) or _text(proposal.get("proposed_change")))
    needs_risks = not _string_list(proposal.get("risks"))
    needs_dependencies = not _string_list(proposal.get("dependencies"))
    if not needs_objective and not needs_risks and not needs_dependencies:
        return run
    fields = _artifact_fields(root, run, proposal)
    refs = list(run.get("source_artifact_refs") or [])
    if needs_objective and fields.get("objective"):
        proposal["objective"] = fields["objective"]
        if fields["objective_ref"] not in refs:
            refs.append(fields["objective_ref"])
    if needs_risks and fields.get("risks"):
        proposal["risks"] = fields["risks"]
        if fields["risks_ref"] not in refs:
            refs.append(fields["risks_ref"])
    if needs_dependencies and fields.get("dependencies"):
        proposal["dependencies"] = fields["dependencies"]
        if fields["dependencies_ref"] not in refs:
            refs.append(fields["dependencies_ref"])
    run["source_artifact_refs"] = refs
    return run
