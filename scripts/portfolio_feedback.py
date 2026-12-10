import copy
import hashlib
import json
from pathlib import Path

from scripts.runtime_state import PRODUCTION_V1_DIR, resolve_state_dir


UNKNOWN = "unknown"


class FeedbackError(ValueError):
    pass


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def _repo_ref(root, path):
    return str(Path(path).resolve(strict=False).relative_to(Path(root).resolve(strict=False)))


def _canonical_hash(payload):
    comparable = copy.deepcopy(payload)
    comparable.pop("content_hash", None)
    encoded = json.dumps(comparable, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _base_outcome(*, outcome_id, source_system, source_run, request_type, work_item_id, product_id, candidate_id, proposal_id, repository, source_ref):
    return {
        "schema_version": 1,
        "outcome_id": outcome_id,
        "source_system": source_system,
        "source_run": source_run,
        "request_type": request_type,
        "work_item_id": work_item_id,
        "product_id": product_id,
        "candidate_id": candidate_id,
        "proposal_id": proposal_id,
        "repository": repository,
        "github_issue": None,
        "pull_request": None,
        "agent_done": {"observed": False},
        "lifecycle_state": UNKNOWN,
        "signals": {},
        "decision_refs": [],
        "verification": None,
        "quality_gate": None,
        "observed_at": None,
        "traceability": {},
        "provenance": {"source_artifact": source_ref},
        "source_evidence_refs": [source_ref],
    }


def _finish(outcome):
    outcome["content_hash"] = _canonical_hash(outcome)
    return outcome


def _signal(signal_type, meaning, *, source_ref, value=True):
    return {"type": signal_type, "value": value, "meaning": meaning, "source_ref": source_ref}


def ingest_outcome_record(payload, *, source_ref):
    if not isinstance(payload, dict):
        raise FeedbackError("outcome evidence must be an object")
    if payload.get("trial_id") == "m5-3-bookshelf-evo-001" or payload.get("state") == "AGENT_DONE":
        return _ingest_m5_payload(payload, source_ref=source_ref)
    if payload.get("artifact_id") == "M7-FINAL-CLOSEOUT-RETURN-DEADLINE-THEATER":
        return _ingest_m7_payload(payload, source_ref=source_ref)
    if payload.get("decision_id") and payload.get("decision_type"):
        return _ingest_decision_payload(payload, source_ref=source_ref)
    raise FeedbackError("unknown outcome evidence source")


def ingest_m5_bookshelf_outcome(path):
    return ingest_outcome_record(_load_json(path), source_ref="docs/m5-e2e-trial-bookshelf-evo-001.json")


def _ingest_m5_payload(payload, *, source_ref):
    common = payload.get("common_handoff") if isinstance(payload.get("common_handoff"), dict) else {}
    trace = payload.get("traceability") if isinstance(payload.get("traceability"), dict) else {}
    issue = trace.get("github_issue") if isinstance(trace.get("github_issue"), dict) else {}
    pr = trace.get("implementation_pr") if isinstance(trace.get("implementation_pr"), dict) else {}
    agent_done = trace.get("terminal_agent_done") if isinstance(trace.get("terminal_agent_done"), dict) else {}
    work_item_id = _string(common.get("work_item_id") or trace.get("work_item_id"))
    proposal_id = _string(common.get("proposal_id") or trace.get("proposal_id"))
    repository = _string(common.get("repository") or payload.get("target_repository"))
    if not work_item_id or not proposal_id or not repository:
        raise FeedbackError("M5 evidence is missing required identity")
    outcome = _base_outcome(
        outcome_id=f"m9:existing-project:{work_item_id}",
        source_system="idea-foundry",
        source_run=_string(common.get("source_run") or trace.get("source_run")),
        request_type="existing-project",
        work_item_id=work_item_id,
        product_id=_string(common.get("product_id") or trace.get("product_id")) or None,
        candidate_id=None,
        proposal_id=proposal_id,
        repository=repository,
        source_ref=source_ref,
    )
    outcome["github_issue"] = {
        "number": issue.get("number"),
        "url": issue.get("url"),
        "state": issue.get("state"),
        "terminal_label": issue.get("terminal_label"),
    }
    outcome["pull_request"] = {
        "number": pr.get("number"),
        "url": pr.get("url"),
        "state": pr.get("state"),
        "merge_sha": pr.get("merge_sha"),
        "merged_at": pr.get("merged_at"),
    }
    outcome["agent_done"] = {"observed": bool(agent_done.get("observed"))}
    outcome["lifecycle_state"] = "agent_done" if outcome["agent_done"]["observed"] else UNKNOWN
    outcome["verification"] = trace.get("agent_kit", {}).get("verification") if isinstance(trace.get("agent_kit"), dict) else None
    outcome["quality_gate"] = trace.get("agent_kit", {}).get("quality_gate") if isinstance(trace.get("agent_kit"), dict) else None
    outcome["observed_at"] = pr.get("merged_at")
    outcome["signals"] = {
        "improvement_selected": _signal("improvement_selected", "Human review selected this improvement for implementation handoff.", source_ref=source_ref),
    }
    if pr.get("state") == "MERGED":
        outcome["signals"]["pull_request_merged"] = _signal("pull_request_merged", "Implementation PR merged; this is technical completion evidence, not business success.", source_ref=source_ref)
    if outcome["agent_done"]["observed"]:
        outcome["signals"]["implementation_terminal_agent_done"] = _signal("implementation_terminal_agent_done", "koki-agent-kit terminal agent:done was observed.", source_ref=source_ref)
    outcome["traceability"] = {
        "source_work_item_id": trace.get("source_work_item_id") or common.get("traceability", {}).get("source_work_item_id"),
        "work_item_id": work_item_id,
        "github_issue_number": issue.get("number"),
        "pull_request_number": pr.get("number"),
    }
    return _finish(outcome)


def ingest_m7_return_deadline_outcome(path):
    return ingest_outcome_record(_load_json(path), source_ref="docs/m7-final-closeout-return-deadline-theater.json")


def _ingest_m7_payload(payload, *, source_ref):
    product_id = _string(payload.get("product_id"))
    repository = _string(payload.get("repository"))
    issue = payload.get("initial_issue") if isinstance(payload.get("initial_issue"), dict) else {}
    pr = payload.get("implementation_pr") if isinstance(payload.get("implementation_pr"), dict) else {}
    if not product_id or not repository or not issue.get("number") or not pr.get("number"):
        raise FeedbackError("M7 evidence is missing required identity")
    work_item_id = "M7-3A3-IDEA-2026-003-COMMON-HANDOFF"
    outcome = _base_outcome(
        outcome_id=f"m9:new-project:{payload['trial_id']}",
        source_system="idea-foundry",
        source_run="m3-final-2026-08-13-001",
        request_type="new-project",
        work_item_id=work_item_id,
        product_id=product_id,
        candidate_id=product_id,
        proposal_id=None,
        repository=repository,
        source_ref=source_ref,
    )
    outcome["github_issue"] = {
        "number": issue.get("number"),
        "url": issue.get("url"),
        "state": issue.get("state"),
        "terminal_label": issue.get("terminal_label"),
    }
    outcome["pull_request"] = {
        "number": pr.get("number"),
        "url": None,
        "state": pr.get("state"),
        "merge_sha": pr.get("merged_commit"),
        "merged_at": None,
    }
    outcome["agent_done"] = {"observed": issue.get("terminal_label") == "agent:done"}
    outcome["lifecycle_state"] = "agent_done" if outcome["agent_done"]["observed"] else UNKNOWN
    outcome["verification"] = payload.get("verification", {}).get("observed_after_implementation_merge", {}).get("verify_sh")
    outcome["quality_gate"] = "observed_through_koki_agent_kit"
    outcome["observed_at"] = None
    outcome["signals"] = {
        "product_candidate_selected": _signal("product_candidate_selected", "Human selected this product candidate for the controlled new-project trial.", source_ref=source_ref),
        "repository_creation_approved": _signal("repository_creation_approved", "Human approved repository creation for the selected product.", source_ref=source_ref),
    }
    if pr.get("state") == "MERGED":
        outcome["signals"]["pull_request_merged"] = _signal("pull_request_merged", "Implementation PR merged; this is technical completion evidence, not business success.", source_ref=source_ref)
    if outcome["agent_done"]["observed"]:
        outcome["signals"]["implementation_terminal_agent_done"] = _signal("implementation_terminal_agent_done", "koki-agent-kit terminal agent:done was observed.", source_ref=source_ref)
    outcome["traceability"] = {
        "source_candidate_id": product_id,
        "work_item_id": work_item_id,
        "github_issue_number": issue.get("number"),
        "pull_request_number": pr.get("number"),
    }
    outcome["source_evidence_refs"].extend(
        [
            "docs/m7-3a3-return-deadline-theater-common-handoff.json",
            "docs/m7-3a3-return-deadline-theater-product-definition.json",
        ]
    )
    return _finish(outcome)


def ingest_m8_decision_outcomes(path):
    payload = _load_json(path)
    if not isinstance(payload, list):
        raise FeedbackError("M8 decision log must be a list")
    return [_ingest_decision_payload(item, source_ref="docs/m8-telegram-product-decisions-log.json") for item in payload]


def _run_state_ref(root, path):
    try:
        return _repo_ref(root, path)
    except ValueError:
        return f"state:{PRODUCTION_V1_DIR}/{Path(path).name}"


def ingest_production_v1_run_outcomes(root, state_dir=None):
    root = Path(root)
    state_dir = resolve_state_dir(state_dir if state_dir is not None else root / "docs")
    outcomes = []
    for path in sorted(state_dir.glob("production-v1-run-*-state.json")):
        payload = _load_json(path)
        if payload.get("run_type") != "existing-project" or payload.get("state") != "COMPLETE":
            continue
        if not payload.get("feedback", {}).get("m9_feedback_connected"):
            continue
        rel = _run_state_ref(root, path)
        outcomes.append(_ingest_production_v1_run_payload(payload, source_ref=rel))
    return outcomes


def _ingest_production_v1_run_payload(payload, *, source_ref):
    work_item_id = _string(payload.get("work_item_id"))
    proposal_id = _string(payload.get("proposal_id"))
    repository = _string(payload.get("repository"))
    if not work_item_id or not proposal_id or not repository:
        raise FeedbackError("Production V1 run evidence is missing required identity")
    context = payload.get("pending_decision_context") if isinstance(payload.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    external = payload.get("external_identities") if isinstance(payload.get("external_identities"), dict) else {}
    observed = payload.get("last_observed_external_state") if isinstance(payload.get("last_observed_external_state"), dict) else {}
    issue = observed.get("github_issue") if isinstance(observed.get("github_issue"), dict) else {}
    pr = observed.get("pull_request") if isinstance(observed.get("pull_request"), dict) else {}
    outcome = _base_outcome(
        outcome_id=f"m9:existing-project:{work_item_id}",
        source_system="idea-foundry",
        source_run=_string(payload.get("run_id")),
        request_type="existing-project",
        work_item_id=work_item_id,
        product_id=_string(payload.get("product_id")) or None,
        candidate_id=None,
        proposal_id=proposal_id,
        repository=repository,
        source_ref=source_ref,
    )
    outcome["github_issue"] = {
        "number": issue.get("number") or external.get("github_issue_number"),
        "url": issue.get("url"),
        "state": issue.get("state"),
        "terminal_label": "agent:done" if payload.get("last_observed_external_state", {}).get("agent_done") is True else None,
    }
    outcome["pull_request"] = {
        "number": pr.get("number") or external.get("pull_request_number"),
        "url": pr.get("url"),
        "state": pr.get("state"),
        "merge_sha": pr.get("merge_sha") or external.get("merge_sha"),
        "merged_at": pr.get("merged_at"),
    }
    outcome["agent_done"] = {"observed": payload.get("last_observed_external_state", {}).get("agent_done") is True}
    outcome["lifecycle_state"] = "agent_done" if outcome["agent_done"]["observed"] else UNKNOWN
    outcome["observed_at"] = payload.get("updated_at")
    outcome["decision_refs"] = [_string(context.get("decision_id"))] if _string(context.get("decision_id")) else []
    outcome["signals"] = {
        "improvement_selected": _signal("improvement_selected", "Human review selected this Production V1 improvement for implementation handoff.", source_ref=source_ref),
    }
    if outcome["pull_request"]["state"] == "MERGED":
        outcome["signals"]["pull_request_merged"] = _signal("pull_request_merged", "Implementation PR merged; this is technical completion evidence, not business success.", source_ref=source_ref)
    if outcome["agent_done"]["observed"]:
        outcome["signals"]["implementation_terminal_agent_done"] = _signal(
            "implementation_terminal_agent_done",
            f"koki-agent-kit terminal agent:done was observed for Issue #{outcome['github_issue']['number']}.",
            source_ref=source_ref,
        )
    outcome["traceability"] = {
        "source_proposal_id": proposal.get("source_proposal_id"),
        "work_item_id": work_item_id,
        "github_issue_number": outcome["github_issue"]["number"],
        "pull_request_number": outcome["pull_request"]["number"],
    }
    outcome["source_evidence_refs"].extend(payload.get("source_artifact_refs") or [])
    return _finish(outcome)


def _ingest_decision_payload(decision, *, source_ref):
    decision_id = _string(decision.get("decision_id"))
    decision_type = _string(decision.get("decision_type"))
    target = decision.get("target") if isinstance(decision.get("target"), dict) else {}
    if not decision_id or not decision_type:
        raise FeedbackError("decision evidence is missing required identity")
    work_item_id = _string(decision.get("work_item_id") or target.get("work_item_id")) or None
    outcome = _base_outcome(
        outcome_id=f"m9:decision:{decision_id}",
        source_system="idea-foundry",
        source_run=_string(decision.get("source_run")),
        request_type=target.get("request_type"),
        work_item_id=work_item_id,
        product_id=(decision.get("product") or {}).get("product_id") if isinstance(decision.get("product"), dict) else None,
        candidate_id=(decision.get("candidate") or {}).get("candidate_id") if isinstance(decision.get("candidate"), dict) else target.get("candidate_id"),
        proposal_id=(decision.get("proposal") or {}).get("proposal_id") if isinstance(decision.get("proposal"), dict) else target.get("proposal_id"),
        repository=(decision.get("repository") or {}).get("full_name") if isinstance(decision.get("repository"), dict) else target.get("repository"),
        source_ref=source_ref,
    )
    result = decision.get("result")
    signal_type = f"{decision_type}_{'accepted' if result in {'approved', 'selected'} else 'rejected'}"
    outcome["signals"] = {
        signal_type: _signal(signal_type, "Product decision signal; not implementation authority.", source_ref=source_ref, value=result)
    }
    outcome["decision_refs"] = [decision_id]
    outcome["lifecycle_state"] = "decision_only"
    outcome["observed_at"] = decision.get("observed_at")
    return _finish(outcome)


def _ingest_m4_not_selected_improvements(root):
    payload = _load_json(Path(root) / "docs/m4-managed-trial/bookShelf-m4-5-evaluation.json")
    selected = set(payload["human_review"]["selected_candidate_ids"])
    outcomes = []
    for proposal in payload["review_packet"]["proposals"]:
        proposal_id = proposal["proposal_id"]
        if proposal_id in selected:
            continue
        outcome = _base_outcome(
            outcome_id=f"m9:decision:bookshelf:{proposal_id}:not-selected",
            source_system="idea-foundry",
            source_run=payload["source_trial"]["trial_id"],
            request_type="existing-project",
            work_item_id=None,
            product_id="bookshelf",
            candidate_id=None,
            proposal_id=proposal_id,
            repository=payload["source_trial"]["target_repository"],
            source_ref="docs/m4-managed-trial/bookShelf-m4-5-evaluation.json",
        )
        outcome["lifecycle_state"] = "decision_only"
        outcome["signals"] = {
            "improvement_not_selected": _signal("improvement_not_selected", "Human review selected another proposal; this proposal was not selected for implementation handoff. This is not explicit rejection evidence.", source_ref=outcome["provenance"]["source_artifact"])
        }
        outcome["traceability"] = {"proposal_rank": proposal.get("rank")}
        outcomes.append(_finish(outcome))
    return outcomes


def append_outcome(existing_outcomes, outcome):
    if not isinstance(existing_outcomes, list):
        raise FeedbackError("outcome log must be a list")
    incoming = _rehash(outcome)
    current = [_rehash(item) for item in existing_outcomes]
    for recorded in current:
        if recorded.get("outcome_id") == incoming.get("outcome_id"):
            if recorded.get("content_hash") == incoming.get("content_hash"):
                replay = copy.deepcopy(incoming)
                replay["replay_of"] = recorded["outcome_id"]
                return {"status": "replayed", "outcome": replay, "outcomes": current}
            _check_terminal_contradiction(recorded, incoming)
            raise FeedbackError("conflicting outcome replay")
        _check_terminal_contradiction(recorded, incoming)
    current.append(incoming)
    return {"status": "appended", "outcome": incoming, "outcomes": current}


def _rehash(outcome):
    if not isinstance(outcome, dict):
        raise FeedbackError("outcome must be an object")
    updated = copy.deepcopy(outcome)
    updated["content_hash"] = _canonical_hash(updated)
    return updated


def _check_terminal_contradiction(left, right):
    left_pr = left.get("pull_request") if isinstance(left.get("pull_request"), dict) else None
    right_pr = right.get("pull_request") if isinstance(right.get("pull_request"), dict) else None
    if not left_pr or not right_pr:
        return
    same_repo = left.get("repository") == right.get("repository")
    same_pr = left_pr.get("number") == right_pr.get("number") and left_pr.get("number") is not None
    if same_repo and same_pr and left_pr.get("state") != right_pr.get("state"):
        raise FeedbackError("contradictory terminal state")


def replay_historical_feedback(root):
    root = Path(root)
    outcomes = []
    sources = [
        ingest_m5_bookshelf_outcome(root / "docs/m5-e2e-trial-bookshelf-evo-001.json"),
        ingest_m7_return_deadline_outcome(root / "docs/m7-final-closeout-return-deadline-theater.json"),
        *_ingest_m4_not_selected_improvements(root),
        *ingest_m8_decision_outcomes(root / "docs/m8-telegram-product-decisions-log.json"),
        *ingest_production_v1_run_outcomes(root),
    ]
    for outcome in sources:
        outcomes = append_outcome(outcomes, outcome)["outcomes"]
    return outcomes


def derive_portfolio_knowledge(outcomes):
    if not isinstance(outcomes, list):
        raise FeedbackError("outcomes must be a list")
    knowledge = {"schema_version": 1, "outcome_ids": [], "products": {}, "provenance": []}
    for outcome in outcomes:
        product_key = outcome.get("product_id") or outcome.get("repository") or outcome.get("work_item_id") or UNKNOWN
        product = knowledge["products"].setdefault(
            product_key,
            {
                "product_id": outcome.get("product_id"),
                "repositories": [],
                "implemented_candidates": [],
                "implemented_improvements": [],
                "not_selected_improvements": [],
                "explicitly_rejected_improvements": [],
                "handoff_outcomes": [],
                "implementation_outcomes": [],
            },
        )
        if outcome.get("repository") and outcome["repository"] not in product["repositories"]:
            product["repositories"].append(outcome["repository"])
        if outcome.get("candidate_id") and outcome["signals"].get("implementation_terminal_agent_done"):
            product["implemented_candidates"].append(_learning_item(outcome, "candidate_id"))
        if outcome.get("proposal_id") and outcome["signals"].get("implementation_terminal_agent_done"):
            product["implemented_improvements"].append(_learning_item(outcome, "proposal_id"))
        if outcome.get("proposal_id") and outcome["signals"].get("improvement_not_selected"):
            product["not_selected_improvements"].append(_learning_item(outcome, "proposal_id"))
        if outcome.get("proposal_id") and outcome["signals"].get("improvement_explicitly_rejected"):
            product["explicitly_rejected_improvements"].append(_learning_item(outcome, "proposal_id"))
        if outcome.get("signals", {}).get("pull_request_merged") or outcome.get("signals", {}).get("implementation_terminal_agent_done"):
            product["implementation_outcomes"].append(
                {
                    "outcome_id": outcome["outcome_id"],
                    "repository": outcome.get("repository"),
                    "issue": outcome.get("github_issue"),
                    "pull_request": outcome.get("pull_request"),
                    "agent_done": outcome.get("agent_done"),
                    "provenance": outcome.get("provenance"),
                }
            )
        if outcome.get("lifecycle_state") == "decision_only":
            product["handoff_outcomes"].append({"outcome_id": outcome["outcome_id"], "signals": sorted(outcome.get("signals", {})), "provenance": outcome.get("provenance")})
        knowledge["outcome_ids"].append(outcome["outcome_id"])
        knowledge["provenance"].append({"outcome_id": outcome["outcome_id"], "source": outcome.get("provenance", {}).get("source_artifact")})
    for product in knowledge["products"].values():
        product["repositories"].sort()
    return knowledge


def _learning_item(outcome, identity_key):
    return {
        identity_key: outcome.get(identity_key),
        "outcome_id": outcome["outcome_id"],
        "repository": outcome.get("repository"),
        "work_item_id": outcome.get("work_item_id"),
        "provenance": outcome.get("provenance"),
    }


def validate_portfolio_knowledge(knowledge):
    if not isinstance(knowledge, dict):
        raise FeedbackError("portfolio knowledge must be an object")
    if not isinstance(knowledge.get("products"), dict):
        raise FeedbackError("portfolio knowledge products are missing")
    if not isinstance(knowledge.get("outcome_ids"), list):
        raise FeedbackError("portfolio knowledge outcome_ids are missing")
    return knowledge


def _authority():
    return {
        "implementation_write_approved": False,
        "agent_ready_allowed": False,
        "fleet_authorized": False,
        "repository_creation_approved": False,
        "github_issue_creation_approved": False,
        "merge_approved": False,
    }


def build_new_product_learning_context(knowledge):
    knowledge = validate_portfolio_knowledge(knowledge)
    implemented = []
    for product in knowledge["products"].values():
        implemented.extend(copy.deepcopy(product.get("implemented_candidates") or []))
    return {"schema_version": 1, "read_only": True, "implemented_candidates": implemented, "authority": _authority()}


def build_existing_product_learning_context(knowledge, *, repository):
    knowledge = validate_portfolio_knowledge(knowledge)
    implemented = []
    not_selected = []
    explicitly_rejected = []
    for product in knowledge["products"].values():
        if repository not in (product.get("repositories") or []):
            continue
        implemented.extend(copy.deepcopy(product.get("implemented_improvements") or []))
        not_selected.extend(copy.deepcopy(product.get("not_selected_improvements") or []))
        explicitly_rejected.extend(copy.deepcopy(product.get("explicitly_rejected_improvements") or []))
    return {
        "schema_version": 1,
        "read_only": True,
        "repository": repository,
        "implemented_improvements": implemented,
        "not_selected_improvements": not_selected,
        "explicitly_rejected_improvements": explicitly_rejected,
        "authority": _authority(),
    }


def write_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def build_m9_artifacts(root):
    outcomes = replay_historical_feedback(root)
    knowledge = derive_portfolio_knowledge(outcomes)
    return {
        "outcomes": outcomes,
        "knowledge": knowledge,
        "new_product_learning_context": build_new_product_learning_context(knowledge),
        "existing_product_learning_context_bookshelf": build_existing_product_learning_context(knowledge, repository="kyamada1928/BookShelf"),
    }


def write_m9_artifacts(root, artifacts):
    root = Path(root)
    write_json(root / "docs/m9-normalized-outcomes.json", artifacts["outcomes"])
    write_json(root / "docs/m9-portfolio-knowledge.json", artifacts["knowledge"])
    write_json(root / "docs/m9-new-product-learning-context.json", artifacts["new_product_learning_context"])
    write_json(root / "docs/m9-existing-product-learning-context-bookshelf.json", artifacts["existing_product_learning_context_bookshelf"])
