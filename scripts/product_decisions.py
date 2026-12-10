import copy
import hashlib
import json
import re


DECISION_TYPES = {
    "new_product_candidate_selection": {
        "track": "new-product",
        "positive": "selected",
        "negative": "rejected",
        "identity_keys": ("candidate_id",),
    },
    "existing_product_improvement_selection": {
        "track": "existing-product",
        "positive": "selected",
        "negative": "rejected",
        "deferred": "deferred",
        "identity_keys": ("product_id", "proposal_id"),
    },
    "handoff_confirmation": {
        "track": "handoff",
        "positive": "approved",
        "negative": "rejected",
        "identity_keys": ("work_item_id", "request_type"),
    },
    "repository_creation_approval": {
        "track": "repository",
        "positive": "approved",
        "negative": "rejected",
        "identity_keys": ("repository",),
    },
    "initial_issue_approval": {
        "track": "initial-issue",
        "positive": "approved",
        "negative": "rejected",
        "identity_keys": ("candidate_id", "repository", "work_item_id", "draft_fingerprint", "lifecycle_state"),
    },
    "continuous_loop_recovery": {
        "track": "recovery",
        "positive": "approved",
        "negative": "rejected",
        "identity_keys": ("repository", "incident_id"),
    },
}

REPOSITORY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]+$")


class ProductDecisionError(ValueError):
    pass


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def _require_string(name, value):
    text = _string(value)
    if not text:
        raise ProductDecisionError(f"{name} is missing")
    return text


def _require_mapping(name, value):
    if not isinstance(value, dict) or not value:
        raise ProductDecisionError(f"{name} identity is missing")
    return value


def _clean_mapping(value):
    if not isinstance(value, dict):
        return None
    return copy.deepcopy(value)


def _repository_full_name(decision, target):
    repository = _string(target.get("repository"))
    repo_record = decision.get("repository")
    if not repository and isinstance(repo_record, dict):
        repository = _string(repo_record.get("full_name"))
        owner = _string(repo_record.get("owner"))
        name = _string(repo_record.get("name"))
        if not repository and owner and name:
            repository = f"{owner}/{name}"
    if not repository:
        raise ProductDecisionError("repository identity is required")
    if not REPOSITORY_RE.fullmatch(repository):
        raise ProductDecisionError("repository identity is invalid")
    owner, name = repository.split("/", 1)
    if owner.endswith("-") or name in {".", ".."}:
        raise ProductDecisionError("repository identity is invalid")
    return {"owner": owner, "name": name, "full_name": repository}


def _validate_target(decision_type, decision, target):
    spec = DECISION_TYPES[decision_type]
    if target.get("track") != spec["track"]:
        raise ProductDecisionError("invalid decision/target combination")
    if decision_type == "repository_creation_approval":
        repository = _repository_full_name(decision, target)
        target["repository"] = repository["full_name"]
        return repository
    if decision_type == "initial_issue_approval":
        for key in spec["identity_keys"]:
            _require_string(key, target.get(key))
        if target.get("lifecycle_state") != "INITIAL_ISSUE_READY":
            raise ProductDecisionError("invalid decision/target combination")
        if not re.fullmatch(r"[0-9a-f]{64}", target.get("draft_fingerprint") or ""):
            raise ProductDecisionError("draft fingerprint is invalid")
        repository = _repository_full_name(decision, target)
        target["repository"] = repository["full_name"]
        candidate = decision.get("candidate")
        if isinstance(candidate, dict) and _string(candidate.get("candidate_id")):
            if candidate["candidate_id"] != target["candidate_id"]:
                raise ProductDecisionError("invalid decision/target combination")
        return repository
    for key in spec["identity_keys"]:
        _require_string(key, target.get(key))
    if decision_type == "new_product_candidate_selection":
        candidate = decision.get("candidate")
        if isinstance(candidate, dict) and _string(candidate.get("candidate_id")):
            if candidate["candidate_id"] != target["candidate_id"]:
                raise ProductDecisionError("invalid decision/target combination")
    if decision_type == "existing_product_improvement_selection":
        proposal = decision.get("proposal")
        if isinstance(proposal, dict) and _string(proposal.get("proposal_id")):
            if proposal["proposal_id"] != target["proposal_id"]:
                raise ProductDecisionError("invalid decision/target combination")
    return None


def _authorities(decision_type, result):
    return {
        "candidate_selected": decision_type == "new_product_candidate_selection" and result == "selected",
        "existing_improvement_selected": decision_type == "existing_product_improvement_selection" and result == "selected",
        "handoff_confirmed": decision_type == "handoff_confirmation" and result == "approved",
        "repository_creation_approved": decision_type == "repository_creation_approval" and result == "approved",
        "initial_issue_approved": decision_type == "initial_issue_approval" and result == "approved",
        "continuous_loop_recovery_approved": decision_type == "continuous_loop_recovery" and result == "approved",
        "implementation_write_approved": False,
        "agent_ready_allowed": False,
    }


def _canonical_hash(decision):
    comparable = copy.deepcopy(decision)
    comparable.pop("content_hash", None)
    comparable.pop("replay_of", None)
    encoded = json.dumps(comparable, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_decision(decision):
    if not isinstance(decision, dict):
        raise ProductDecisionError("decision must be an object")
    decision_id = _require_string("decision_id", decision.get("decision_id"))
    decision_type = _require_string("decision_type", decision.get("decision_type"))
    if decision_type not in DECISION_TYPES:
        raise ProductDecisionError("unknown decision type")
    spec = DECISION_TYPES[decision_type]
    result = _require_string("result", decision.get("result")).lower()
    allowed = {spec["positive"], spec["negative"]}
    if spec.get("deferred"):
        allowed.add(spec["deferred"])
    if result not in allowed:
        raise ProductDecisionError("result is invalid")
    target = copy.deepcopy(_require_mapping("target", decision.get("target")))
    repository = _validate_target(decision_type, decision, target)
    normalized = {
        "schema_version": 1,
        "decision_id": decision_id,
        "decision_type": decision_type,
        "target": target,
        "result": result,
        "effective": result == spec["positive"],
        "human_actor": _clean_mapping(decision.get("human_actor")) or {},
        "source_run": _require_string("source_run", decision.get("source_run")),
        "work_item_id": _string(decision.get("work_item_id")) or target.get("work_item_id"),
        "candidate": _clean_mapping(decision.get("candidate")),
        "proposal": _clean_mapping(decision.get("proposal")),
        "product": _clean_mapping(decision.get("product")),
        "repository": repository,
        "observed_at": _require_string("observed_at", decision.get("observed_at")),
        "provenance": _clean_mapping(decision.get("provenance")) or {},
        "authorities": _authorities(decision_type, result),
    }
    if not normalized["human_actor"]:
        raise ProductDecisionError("human actor representation is missing")
    if not normalized["work_item_id"] and decision_type in {
        "handoff_confirmation",
        "existing_product_improvement_selection",
        "initial_issue_approval",
    }:
        raise ProductDecisionError("work_item_id is missing")
    normalized["content_hash"] = _canonical_hash(normalized)
    return normalized


def append_decision(existing_log, decision, *, invalidated_decision_ids=None):
    if not isinstance(existing_log, list):
        raise ProductDecisionError("decision log must be a list")
    invalidated = {item for item in (invalidated_decision_ids or set()) if isinstance(item, str) and item}
    normalized = validate_decision(decision)
    next_log = list(existing_log)
    for item in next_log:
        recorded = validate_decision(item)
        if recorded["decision_id"] == normalized["decision_id"]:
            if recorded["content_hash"] == normalized["content_hash"]:
                replay = copy.deepcopy(normalized)
                replay["replay_of"] = recorded["decision_id"]
                return {"status": "replayed", "decision": replay, "log": next_log}
            raise ProductDecisionError("conflicting duplicate decision")
        if recorded["decision_id"] in invalidated:
            continue
        if recorded["decision_type"] == normalized["decision_type"] and recorded["target"] == normalized["target"]:
            if recorded["content_hash"] == normalized["content_hash"]:
                replay = copy.deepcopy(normalized)
                replay["replay_of"] = recorded["decision_id"]
                return {"status": "replayed", "decision": replay, "log": next_log}
            raise ProductDecisionError("conflicting duplicate decision")
    next_log.append(normalized)
    return {"status": "appended", "decision": normalized, "log": next_log}
