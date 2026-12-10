import json
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "schemas"

OBJECTIVE_MAX_LENGTH = 2000

PROTECTED_IMPLEMENTATION_POLICY_FIELDS = {
    "approval_policy",
    "branch_name",
    "branch_naming_policy",
    "codex_model",
    "commit_policy",
    "direct_main_push",
    "force_push",
    "koki_agent_kit_runtime_state",
    "merge_policy",
    "model",
    "protected_paths",
    "push_policy",
    "recovery_policy",
    "sandbox",
    "sandbox_mode",
    "verification_commands",
    "verify_commands",
}

# Generic English tokens that are also policy keys. Matching them as free text
# falsely blocks legitimate product prose (e.g. "attribution model").
# JSON keys remain blocked via validate_common_handoff key checks.
AMBIGUOUS_POLICY_FREE_TEXT_TOKENS = frozenset({"model", "sandbox"})


def protected_policy_tokens_for_free_text():
    return sorted(
        (
            field
            for field in PROTECTED_IMPLEMENTATION_POLICY_FIELDS
            if field not in AMBIGUOUS_POLICY_FREE_TEXT_TOKENS
        ),
        key=len,
        reverse=True,
    )


class CommonHandoffValidationError(ValueError):
    pass


def _load_schema(name):
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


def _schema_errors(schema_name, payload):
    schema = _load_schema(schema_name)
    Draft202012Validator.check_schema(schema)
    return sorted(Draft202012Validator(schema).iter_errors(payload), key=lambda error: list(error.path))


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def _non_empty_list(value):
    if not isinstance(value, list):
        return []
    cleaned = [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return cleaned if len(cleaned) == len(value) else []


def _require_string(name, value):
    text = _string(value)
    if not text:
        raise CommonHandoffValidationError(f"{name} is missing")
    return text


def _require_list(name, value):
    items = _non_empty_list(value)
    if not items:
        raise CommonHandoffValidationError(f"{name} are empty")
    return items


def compact_slice_objective(proposal):
    """Short 'what this slice achieves' from identity fields, never from verbose summary."""
    if not isinstance(proposal, dict):
        return ""
    slice_info = proposal.get("slice") if isinstance(proposal.get("slice"), dict) else {}
    slice_id = _string(slice_info.get("slice_id"))
    name = _string(slice_info.get("name")) or slice_id
    title = _string(proposal.get("title"))
    goal_title = title
    suffix = f"({slice_id})"
    if slice_id and title.endswith(suffix):
        prefix = title[: -len(suffix)].rstrip()
        name_suffix = f": {name}"
        if name and prefix.endswith(name_suffix):
            goal_title = prefix[: -len(name_suffix)].rstrip()
    if not slice_id:
        return ""
    name_part = f" ({name})" if name else ""
    of_part = f" of {goal_title}" if goal_title else ""
    return f"Implement only implementation slice {slice_id}{name_part}{of_part}."


def bounded_handoff_objective(proposal):
    """Keep schema-valid objectives; project overflow onto slice identity, not truncation."""
    if not isinstance(proposal, dict):
        proposal = {}
    raw = _string(proposal.get("objective")) or _string(proposal.get("proposed_change"))
    if raw and len(raw) <= OBJECTIVE_MAX_LENGTH:
        return raw
    compact = compact_slice_objective(proposal)
    if compact and len(compact) <= OBJECTIVE_MAX_LENGTH:
        return compact
    proposed = _string(proposal.get("proposed_change"))
    if proposed and len(proposed) <= OBJECTIVE_MAX_LENGTH:
        return proposed
    if not raw:
        raise CommonHandoffValidationError("objective is missing")
    raise CommonHandoffValidationError("common-handoff.schema.json validation failed: objective is too long")


def _reject_protected_policy_fields(payload):
    present = sorted(PROTECTED_IMPLEMENTATION_POLICY_FIELDS.intersection(payload.keys()))
    if present:
        raise CommonHandoffValidationError(
            "protected implementation policy override fields are not allowed: " + ", ".join(present)
        )


def validate_common_handoff(payload):
    if not isinstance(payload, dict):
        raise CommonHandoffValidationError("common handoff must be an object")
    _reject_protected_policy_fields(payload)
    if payload.get("source_system") != "idea-foundry":
        raise CommonHandoffValidationError("source_system must be idea-foundry")
    errors = _schema_errors("common-handoff.schema.json", payload)
    if errors:
        detail = "; ".join(error.message for error in errors[:3])
        raise CommonHandoffValidationError(f"common-handoff.schema.json validation failed: {detail}")
    return payload


def build_new_project_common_handoff(build_request, work_item_id, selected_idea_id=None):
    if not isinstance(build_request, dict):
        raise CommonHandoffValidationError("build request must be an object")
    product_id = _require_string("product identity", build_request.get("product_id"))
    source_run = _require_string("source_run", build_request.get("source_run"))
    candidate_source = build_request.get("source_idea_id") if selected_idea_id is None else selected_idea_id
    candidate_id = _require_string("source candidate id", candidate_source)
    work_id = _require_string("work_item_id", work_item_id)

    handoff = {
        "request_type": "new-project",
        "source_system": "idea-foundry",
        "work_item_id": work_id,
        "source_run": source_run,
        "title": _require_string("title", build_request.get("title") or product_id),
        "objective": _require_string("objective", build_request.get("objective")),
        "acceptance_criteria": _require_list("acceptance criteria", build_request.get("acceptance_criteria")),
        "out_of_scope": _require_list("out_of_scope items", build_request.get("out_of_scope")),
        "risks": _non_empty_list(build_request.get("risks"))
        or _non_empty_list(build_request.get("technical_constraints"))
        or ["implementation risk requires human review"],
        "dependencies": _non_empty_list(build_request.get("dependencies")),
        "traceability": {
            "source_system": "idea-foundry",
            "source_run": source_run,
            "work_item_id": work_id,
            "request_type": "new-project",
            "source_candidate_id": candidate_id,
            "product_id": product_id,
            "source_artifacts": _non_empty_list(build_request.get("source_documents")),
        },
        "product_id": product_id,
        "selected_idea_id": candidate_id,
        "implementation_phase": _require_string("implementation_phase", build_request.get("implementation_phase")),
    }
    repository_intent = _string(build_request.get("repository_intent") or build_request.get("target_repository"))
    if repository_intent:
        handoff["repository_intent"] = repository_intent
    return validate_common_handoff(handoff)


def build_existing_project_common_handoff(existing_handoff):
    if not isinstance(existing_handoff, dict):
        raise CommonHandoffValidationError("existing handoff must be an object")
    if existing_handoff.get("request_type") != "existing-project":
        raise CommonHandoffValidationError("request_type is invalid")
    work_id = _require_string("work_item_id", existing_handoff.get("work_item_id"))
    source_run = _require_string("source_run", existing_handoff.get("source_run"))
    proposal_id = _require_string("source proposal id", existing_handoff.get("proposal_id"))
    repository = _require_string("repository", existing_handoff.get("repository"))
    product_id = _require_string("product_id", existing_handoff.get("product_id"))

    source_trace = existing_handoff.get("traceability") if isinstance(existing_handoff.get("traceability"), dict) else {}
    traceability = {
        "source_system": "idea-foundry",
        "source_run": source_run,
        "work_item_id": work_id,
        "request_type": "existing-project",
        "proposal_id": proposal_id,
        "repository": repository,
        "proposal_rank": source_trace.get("proposal_rank"),
        "source_artifacts": source_trace.get("source_artifacts", []),
    }
    if source_trace.get("source_work_item_id"):
        traceability["source_work_item_id"] = source_trace["source_work_item_id"]

    handoff = {
        "request_type": "existing-project",
        "source_system": "idea-foundry",
        "work_item_id": work_id,
        "source_run": source_run,
        "title": _require_string("title", existing_handoff.get("title")),
        "objective": _require_string("objective", existing_handoff.get("objective")),
        "acceptance_criteria": _require_list("acceptance criteria", existing_handoff.get("acceptance_criteria")),
        "out_of_scope": _require_list("out_of_scope items", existing_handoff.get("out_of_scope")),
        "risks": _require_list("risks", existing_handoff.get("risks")),
        "dependencies": _non_empty_list(existing_handoff.get("dependencies")),
        "traceability": traceability,
        "product_id": product_id,
        "repository": repository,
        "proposal_id": proposal_id,
    }
    return validate_common_handoff(handoff)
