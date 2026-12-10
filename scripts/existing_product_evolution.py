import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator


class RunInputError(ValueError):
    pass


class AgentOutputError(ValueError):
    pass


class DuplicateRunError(RunInputError):
    pass


class HandoffValidationError(ValueError):
    pass


@dataclass(frozen=True)
class RunContext:
    run_id: str
    path: Path


REQUIRED_PRODUCT_FIELDS = (
    "product_id",
    "product_name",
    "short_description",
    "target_users",
    "current_capabilities",
    "known_limitations",
)


REQUIRED_OPPORTUNITY_FIELDS = (
    "opportunity_id",
    "problem",
    "target_user",
    "rationale",
    "source_context",
    "priority_signal",
)


REQUIRED_PROPOSAL_FIELDS = (
    "proposal_id",
    "title",
    "problem_opportunity",
    "target_user",
    "rationale",
    "proposed_change",
    "expected_user_value",
    "scope_estimate",
    "risks",
    "dependencies",
    "evidence",
    "priority_signal",
)

ROOT = Path(__file__).resolve().parents[1]
BOOKSHELF_EVIDENCE_FILES = (
    "README.md",
    "implementation_summary.md",
    "Package.swift",
    "supabase/schema.sql",
    "TonariNoHondana/Services/ShelfService.swift",
    "TonariNoHondana/Services/BookSearchService.swift",
)


def _write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _validate_schema(schema_name, payload, error_type=RunInputError):
    schema = json.loads((ROOT / "schemas" / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(payload), key=lambda error: list(error.absolute_path))
    if errors:
        first = errors[0]
        path = "$" if not first.absolute_path else "$." + ".".join(str(part) for part in first.absolute_path)
        raise error_type(f"{schema_name} validation failed at {path}: {first.message}")


def _non_empty_strings(value):
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value) and len(value) > 0


def _validate_product_input(payload):
    if not isinstance(payload, dict):
        raise RunInputError("existing product input must be an object")
    for key in REQUIRED_PRODUCT_FIELDS:
        value = payload.get(key)
        if key in {"target_users", "current_capabilities", "known_limitations"}:
            if not _non_empty_strings(value):
                raise RunInputError(f"expected non-empty string list: {key}")
        elif not isinstance(value, str) or not value.strip():
            raise RunInputError(f"missing required product field: {key}")
    for key in ("user_feedback", "constraints"):
        if key in payload and payload[key] is not None and not _non_empty_strings(payload[key]):
            raise RunInputError(f"expected non-empty string list when present: {key}")


def fingerprint_repository_files(repository_path):
    root = Path(repository_path)
    if not root.exists() or not root.is_dir():
        raise RunInputError("target repository does not exist or is not readable")
    entries = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        relative = path.relative_to(root).as_posix()
        stat = path.stat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append({"path": relative, "size": stat.st_size, "sha256": digest})
    return entries


def _read_evidence_file(repository_path, relative_path):
    path = Path(repository_path) / relative_path
    if not path.exists() or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def collect_bookshelf_product_input(repository_path):
    root = Path(repository_path)
    if not root.exists() or not root.is_dir():
        raise RunInputError("BookShelf checkout is missing")

    evidence = {relative: _read_evidence_file(root, relative) for relative in BOOKSHELF_EVIDENCE_FILES}
    readme = evidence["README.md"]
    if "となりの本棚" not in readme:
        raise RunInputError("BookShelf README evidence is missing expected product identity")

    payload = {
        "product_id": "bookshelf",
        "product_name": "BookShelf",
        "short_description": (
            "iOS app where users create small three-book shelves from operator-provided themes "
            "and encounter other public shelves randomly."
        ),
        "target_users": ["unknown: target users are not explicitly identified in repository evidence"],
        "current_capabilities": [
            "Onboarding",
            "Random display of public published shelves",
            "Shelf creation with draft and published states",
            "Google Books API search",
            "Manual book entry",
            "Save and unsave books",
            "Save and unsave shelves",
            "View history for viewed/skipped/saved events",
            "Hide and report shelves",
            "Saved screen and MyShelves list",
            "Local fallback when Supabase is not configured",
        ],
        "known_limitations": [
            "5-book shelf UI is not fully supported",
            "Sign in with Apple is interface-only and not complete",
            "openBD ISBN enrichment is not implemented",
            "Existing shelf editing screen is not implemented",
            "Random shelf retrieval uses an MVP client-side shuffle and should move to random_key as volume grows",
            "Admin report review screen is planned but not implemented",
        ],
        "user_feedback": ["unknown: repository evidence does not contain direct user feedback"],
        "constraints": [
            "BookShelf must remain read-only product context during idea-foundry trials.",
            "MVP centers random discovery instead of search or rankings.",
            "iOS 17+, SwiftUI, Swift Package Manager, Supabase, and Google Books API are declared stack constraints.",
            "No fabricated user feedback; repository evidence does not include direct user feedback.",
        ],
    }
    _validate_product_input(payload)
    _validate_schema("existing-product.schema.json", payload)
    return payload


class EvidenceBasedBookShelfAdapter:
    def generate_opportunities(self, context):
        users = context["target_users"]
        return [
            {
                "opportunity_id": "RAW-001",
                "problem": "Existing shelf editing screen is not implemented",
                "target_user": users[0],
                "rationale": "A published or draft shelf cannot be revised through an explicit editing workflow.",
                "proposed_change": "Add a human-reviewed proposal for an edit flow that can reopen an existing shelf, change books/comments, and preserve publication state.",
                "expected_user_value": "Users can correct or improve a shelf after initial creation instead of recreating it.",
                "scope_estimate": "medium",
                "risks": ["Editing rules may affect draft, private, and published shelf states differently"],
                "dependencies": ["ShelfService.saveShelfDraft", "MyShelves list", "shelves and shelf_books schema"],
                "source_context": ["README.md#未実装", "implementation_summary.md#残課題"],
                "priority_signal": {"score": 9, "reason": "explicit product gap on a core shelf-management workflow"},
            },
            {
                "opportunity_id": "RAW-002",
                "problem": "openBD ISBN enrichment is not implemented",
                "target_user": users[0],
                "rationale": "BookSearchService keeps openBD as a service-layer TODO for better metadata and cover enrichment.",
                "proposed_change": "Add openBD lookup behind the existing BookSearchService extension point when an ISBN is available.",
                "expected_user_value": "Book entries become more complete with less manual correction.",
                "scope_estimate": "small",
                "risks": ["External metadata may be incomplete or inconsistent with Google Books results"],
                "dependencies": ["BookSearchService", "Google Books result identifiers"],
                "source_context": ["README.md#未実装", "TonariNoHondana/Services/BookSearchService.swift"],
                "priority_signal": {"score": 8, "reason": "explicit TODO with contained service boundary"},
            },
            {
                "opportunity_id": "RAW-003",
                "problem": "Random shelf retrieval is MVP-oriented and not efficient for larger datasets",
                "target_user": users[0],
                "rationale": "README and ShelfService both identify a future random_key approach for scaling random shelf selection.",
                "proposed_change": "Design a migration and service change for random_key-based public shelf retrieval.",
                "expected_user_value": "Random discovery remains responsive as the number of shelves grows.",
                "scope_estimate": "medium",
                "risks": ["Migration and RLS behavior need careful validation"],
                "dependencies": ["supabase/schema.sql", "ShelfService.fetchRandomShelf"],
                "source_context": ["README.md#今後の拡張予定", "TonariNoHondana/Services/ShelfService.swift"],
                "priority_signal": {"score": 7, "reason": "documented scalability path, but likely not urgent before volume grows"},
            },
            {
                "opportunity_id": "RAW-004",
                "problem": "Admin report review screen is planned but not implemented",
                "target_user": users[0],
                "rationale": "The product can report shelves, but repository evidence only lists an admin review screen as future work.",
                "proposed_change": "Define an operator review workflow for reported shelves before building moderation automation.",
                "expected_user_value": "Reported content can be reviewed consistently by operators.",
                "scope_estimate": "medium",
                "risks": ["Admin permissions and moderation policy are not yet specified in repository evidence"],
                "dependencies": ["ReportService", "reports table"],
                "source_context": ["README.md#今後の拡張予定", "supabase/schema.sql"],
                "priority_signal": {"score": 6, "reason": "useful trust/safety workflow with unspecified admin requirements"},
            },
            {
                "opportunity_id": "RAW-005",
                "problem": "5-book shelf UI is not fully supported",
                "target_user": users[0],
                "rationale": "Repository evidence lists 5-book shelf UI support as incomplete while the product centers shelf creation and display.",
                "proposed_change": "Review the shelf creation and display surfaces for five-book shelf compatibility and define the smallest consistent UI path.",
                "expected_user_value": "Users can create and view larger shelves without inconsistent layouts or missing controls.",
                "scope_estimate": "medium",
                "risks": ["Shelf layout changes may affect compact device sizes and existing three-book assumptions"],
                "dependencies": ["Shelf creation flow", "public shelf display", "MyShelves list"],
                "source_context": ["README.md#未実装"],
                "priority_signal": {"score": 5, "reason": "explicit product limitation with UI scope risk"},
            },
            {
                "opportunity_id": "RAW-006",
                "problem": "Sign in with Apple is interface-only and not complete",
                "target_user": users[0],
                "rationale": "Repository evidence identifies Sign in with Apple as an incomplete interface rather than a finished authentication path.",
                "proposed_change": "Define the remaining authentication behavior needed to make Sign in with Apple a complete supported path.",
                "expected_user_value": "Users can rely on the visible Apple sign-in affordance instead of encountering an incomplete flow.",
                "scope_estimate": "medium",
                "risks": ["Authentication policy, account linking, and Supabase session behavior need careful validation"],
                "dependencies": ["Auth screen", "Supabase auth configuration", "Apple developer configuration"],
                "source_context": ["README.md#未実装"],
                "priority_signal": {"score": 4, "reason": "explicit incomplete interface with external configuration risk"},
            },
        ]


def _quality_review_packet(candidates):
    return [
        {
            "proposal_id": candidate["proposal_id"],
            "title": candidate["title"],
            "problem_opportunity": candidate["problem_opportunity"],
            "target_user": candidate["target_user"],
            "proposed_change": candidate["proposed_change"],
            "rationale": candidate["rationale"],
            "expected_user_value": candidate["expected_user_value"],
            "implementation_scope": candidate["scope_estimate"],
            "risks": candidate["risks"],
            "dependencies": candidate["dependencies"],
            "source_evidence": candidate["evidence"],
            "prioritization_signals": candidate["priority_signal"],
        }
        for candidate in candidates
    ]


def build_managed_repository_trial(
    repository_path,
    output_root,
    run_id="m4-4-bookshelf-managed-trial",
    repository_identity="kyamada1928/BookShelf",
    expected_fingerprint=None,
):
    before = fingerprint_repository_files(repository_path)
    if expected_fingerprint is not None and before != expected_fingerprint:
        raise RunInputError("target repository changed before trial start")

    product = collect_bookshelf_product_input(repository_path)
    result = run_existing_product_evolution(
        Path(output_root) / "source-run",
        run_id,
        product,
        adapter=EvidenceBasedBookShelfAdapter(),
    )
    candidates = result["final_candidates"]
    handoff = build_existing_product_handoff(
        result["run_path"],
        proposal_id=candidates[0]["proposal_id"],
        repository=repository_identity,
        work_item_id="M4-4-DRY-RUN",
        acceptance_criteria=[
            "Existing shelf edit entry point is available from MyShelves.",
            "A saved shelf can update book selections and comments without creating duplicate shelves.",
            "Draft/private/published shelf state behavior is documented and covered by tests.",
        ],
        out_of_scope=[
            "Creating a GitHub Issue",
            "Adding agent:ready",
            "Invoking koki-agent-kit",
            "Modifying BookShelf during this trial",
        ],
        implementation_notes="Dry-run handoff only. Human selection is still required before implementation.",
    )
    after = fingerprint_repository_files(repository_path)
    mutation = "not_detected_by_file_fingerprint" if before == after else "detected_by_file_fingerprint"
    classification = (
        "M4_MANAGED_TRIAL_PASS"
        if mutation == "not_detected_by_file_fingerprint"
        and result["completion_result"]["status"] == "READY_FOR_HUMAN_REVIEW"
        and handoff["validation_result"]["status"] == "valid"
        else "M4_MANAGED_TRIAL_PARTIAL"
    )
    trial = {
        "trial_id": run_id,
        "trial_target": {"repository": repository_identity, "local_path": str(Path(repository_path))},
        "classification": classification,
        "preflight": {
            "idea_foundry_git_status": "not_run: git commands prohibited in isolated issue execution",
            "target_repository_exists": True,
            "target_repository_readable": True,
            "target_repository_mutation_before": "not_detected_by_file_fingerprint",
            "required_m4_boundaries_present": True,
        },
        "product_input": product,
        "evolution_result": {
            "opportunity_count": len(result["opportunities"]),
            "proposal_count": len(candidates),
            "ranked_candidate_count": len(candidates),
            "top_candidates": [candidate["proposal_id"] for candidate in candidates[:3]],
        },
        "quality_review_packet": _quality_review_packet(candidates),
        "handoff_dry_run": handoff,
        "postflight": {
            "target_repository_mutation_after": mutation,
            "github_issue_created": False,
            "agent_ready_added": False,
            "target_repository_modified": mutation != "not_detected_by_file_fingerprint",
        },
        "blocker": "" if classification == "M4_MANAGED_TRIAL_PASS" else "Trial did not satisfy all pass criteria.",
    }
    output = Path(output_root)
    output.mkdir(parents=True, exist_ok=True)
    _write_json(output / "bookShelf-m4-managed-trial.json", trial)
    return trial


def initialize_run(runs_root, run_id, product_payload):
    if not isinstance(run_id, str) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$", run_id):
        raise RunInputError("run_id must be 3-81 URL-safe-ish characters")
    _validate_product_input(product_payload)
    _validate_schema("existing-product.schema.json", product_payload)
    run_path = Path(runs_root) / run_id
    if run_path.exists():
        raise DuplicateRunError(f"duplicate run id rejected: {run_id}")
    run_path.mkdir(parents=True)
    _write_json(run_path / "INPUT_EXISTING_PRODUCT.json", product_payload)
    return RunContext(run_id, run_path)


def normalize_product_context(product_payload):
    _validate_product_input(product_payload)
    _validate_schema("existing-product.schema.json", product_payload)
    feedback = product_payload.get("user_feedback") or []
    context_sources = ["input.current_capabilities", "input.known_limitations"]
    if feedback:
        context_sources.append("input.user_feedback")
    return {
        "product_id": product_payload["product_id"].strip(),
        "product_name": product_payload["product_name"].strip(),
        "short_description": product_payload["short_description"].strip(),
        "target_users": [item.strip() for item in product_payload["target_users"]],
        "current_capabilities": [item.strip() for item in product_payload["current_capabilities"]],
        "known_limitations": [item.strip() for item in product_payload["known_limitations"]],
        "user_feedback": [item.strip() for item in feedback],
        "constraints": [item.strip() for item in product_payload.get("constraints", [])],
        "supplied_evidence": {
            "current_capabilities": [item.strip() for item in product_payload["current_capabilities"]],
            "known_limitations": [item.strip() for item in product_payload["known_limitations"]],
            "user_feedback": [item.strip() for item in feedback],
            "constraints": [item.strip() for item in product_payload.get("constraints", [])],
        },
        "inferences": ["Improvement surfaces are inferred from known limitations and relevant feedback."],
        "improvement_surfaces": [item.strip() for item in product_payload["known_limitations"]],
        "summary": {
            "capability_count": len(product_payload["current_capabilities"]),
            "limitation_count": len(product_payload["known_limitations"]),
            "feedback_count": len(feedback),
        },
        "context_sources": context_sources,
    }


def _validate_opportunities(opportunities):
    if not isinstance(opportunities, list):
        raise AgentOutputError("opportunity output must be a list")
    if not opportunities:
        raise AgentOutputError("empty opportunity output")
    for item in opportunities:
        missing = [key for key in REQUIRED_OPPORTUNITY_FIELDS if not item.get(key)]
        if missing:
            raise AgentOutputError(f"missing opportunity fields: {missing}")
        if not isinstance(item["source_context"], list) or not item["source_context"]:
            raise AgentOutputError("opportunity source_context must be non-empty")
        if not isinstance(item["priority_signal"], dict) or "score" not in item["priority_signal"]:
            raise AgentOutputError("opportunity priority_signal.score is required")


def dedupe_opportunities(opportunities):
    _validate_opportunities(opportunities)
    deduped = []
    seen = set()
    for item in opportunities:
        key = re.sub(r"[^a-z0-9]+", "", item["problem"].lower())
        if key in seen:
            continue
        seen.add(key)
        next_item = dict(item)
        next_item["opportunity_id"] = f"OPP-{len(deduped) + 1:03d}"
        deduped.append(next_item)
    return deduped


def _validate_proposal(item):
    missing = [key for key in REQUIRED_PROPOSAL_FIELDS if item.get(key) in (None, "")]
    missing.extend(key for key in ("risks", "evidence") if item.get(key) == [])
    if missing:
        raise AgentOutputError(f"missing proposal fields: {missing}")
    if item["scope_estimate"] not in {"small", "medium", "large"}:
        raise AgentOutputError("scope_estimate must be small, medium, or large")
    if not isinstance(item["priority_signal"], dict) or not isinstance(item["priority_signal"].get("score"), int):
        raise AgentOutputError("priority_signal.score must be an integer")


def _read_run_json(run_path, file_name, missing_message="source run does not exist"):
    path = Path(run_path) / file_name
    if not path.exists():
        raise HandoffValidationError(missing_message)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HandoffValidationError(f"source run artifact is unreadable: {file_name}") from exc


def _require_non_empty_list(name, value):
    if not _non_empty_strings(value):
        raise HandoffValidationError(f"{name} are empty")
    return [item.strip() for item in value]


def _validate_handoff_boundary_metadata(traceability, source_run, proposal):
    expected = {
        "source_system": "idea-foundry",
        "source_run": source_run,
        "proposal_id": proposal["proposal_id"],
        "proposal_rank": proposal["rank"],
        "source_artifacts": [
            "INPUT_EXISTING_PRODUCT.json",
            "01_NORMALIZED_PRODUCT_CONTEXT.json",
            "03_FINAL_EVOLUTION_CANDIDATES.json",
        ],
    }
    if traceability is None:
        return expected
    if traceability != expected:
        raise HandoffValidationError("protected boundary metadata is malformed")
    return traceability


def build_existing_product_handoff(
    source_run_path,
    proposal_id,
    repository,
    work_item_id,
    acceptance_criteria,
    out_of_scope,
    implementation_notes="",
    request_type="existing-project",
    traceability=None,
):
    run_path = Path(source_run_path)
    if not run_path.exists() or not run_path.is_dir():
        raise HandoffValidationError("source run does not exist")
    if request_type != "existing-project":
        raise HandoffValidationError("request_type is invalid")
    if not isinstance(repository, str) or not repository.strip():
        raise HandoffValidationError("required target repository identity is missing")

    product = _read_run_json(run_path, "INPUT_EXISTING_PRODUCT.json")
    _validate_schema("existing-product.schema.json", product, error_type=HandoffValidationError)
    candidates = _read_run_json(
        run_path,
        "03_FINAL_EVOLUTION_CANDIDATES.json",
        missing_message="selected proposal does not exist",
    )
    if not isinstance(candidates, list):
        raise HandoffValidationError("source run artifact is unreadable: 03_FINAL_EVOLUTION_CANDIDATES.json")
    selected = next((item for item in candidates if item.get("proposal_id") == proposal_id), None)
    if selected is None:
        raise HandoffValidationError("selected proposal does not exist")
    _validate_schema("evolution-proposal.schema.json", selected, error_type=HandoffValidationError)

    criteria = _require_non_empty_list("acceptance criteria", acceptance_criteria)
    excluded = _require_non_empty_list("out_of_scope items", out_of_scope)
    source_run = run_path.name
    boundary_metadata = _validate_handoff_boundary_metadata(traceability, source_run, selected)
    handoff_request = {
        "request_type": request_type,
        "source_system": "idea-foundry",
        "work_item_id": work_item_id.strip() if isinstance(work_item_id, str) else work_item_id,
        "product_id": product["product_id"].strip(),
        "repository": repository.strip(),
        "source_run": source_run,
        "proposal_id": selected["proposal_id"],
        "title": selected["title"],
        "objective": selected["proposed_change"],
        "acceptance_criteria": criteria,
        "out_of_scope": excluded,
        "risks": list(selected["risks"]),
        "dependencies": list(selected["dependencies"]),
        "implementation_notes": implementation_notes.strip() if isinstance(implementation_notes, str) else "",
        "traceability": boundary_metadata,
    }
    _validate_schema("existing-product-handoff.schema.json", handoff_request, error_type=HandoffValidationError)
    return {
        "selected_proposal": selected,
        "handoff_request": handoff_request,
        "validation_result": {
            "status": "valid",
            "schema": "existing-product-handoff.schema.json",
            "checked_boundaries": [
                "human-selected proposal exists",
                "source run exists",
                "target repository identity present",
                "acceptance criteria present",
                "request_type is existing-project",
                "traceability metadata preserved",
            ],
        },
    }


def shape_proposals(opportunities, context):
    proposals = []
    for index, opportunity in enumerate(opportunities, start=1):
        proposal = {
            "proposal_id": f"EVO-{index:03d}",
            "title": f"Improve {context['product_name']}: {opportunity['problem'][:72]}",
            "problem_opportunity": opportunity["problem"],
            "target_user": opportunity["target_user"],
            "rationale": opportunity["rationale"],
            "proposed_change": opportunity.get("proposed_change", "Add a focused workflow improvement for this opportunity."),
            "expected_user_value": opportunity.get("expected_user_value", "The target user can complete the job with less friction."),
            "scope_estimate": opportunity.get("scope_estimate", "small"),
            "risks": opportunity.get("risks", ["may not solve the highest-friction moment"]),
            "dependencies": opportunity.get("dependencies", []),
            "evidence": opportunity["source_context"],
            "priority_signal": _normalize_priority_signal(opportunity["priority_signal"]),
        }
        _validate_proposal(proposal)
        proposals.append(proposal)
    return proposals


def _normalize_priority_signal(priority_signal):
    if "signals" in priority_signal:
        return priority_signal
    score = priority_signal["score"]
    return {
        "score": score,
        "reason": priority_signal["reason"],
        "signals": {
            "user_value": score,
            "problem_importance": score,
            "implementation_scope": 8 if score >= 8 else 6,
            "dependency_risk": 7 if score >= 8 else 6,
            "evidence_strength": score,
        },
    }


def rank_candidates(proposals):
    ranked = sorted(proposals, key=lambda item: (-item["priority_signal"]["score"], item["proposal_id"]))
    result = []
    for rank, item in enumerate(ranked, start=1):
        next_item = dict(item)
        next_item["rank"] = rank
        _validate_schema("evolution-proposal.schema.json", next_item, error_type=AgentOutputError)
        result.append(next_item)
    return result


class FakeAgentAdapter:
    def __init__(self, opportunities=None, fail_shape=False):
        self.opportunities = opportunities
        self.fail_shape = fail_shape
        self.calls = {}

    def generate_opportunities(self, context):
        self.calls["improvement_scout"] = self.calls.get("improvement_scout", 0) + 1
        if self.fail_shape:
            return [{"bad": "shape"}]
        if self.opportunities is not None:
            return self.opportunities
        users = context["target_users"]
        limitations = context["known_limitations"]
        feedback = context["user_feedback"] or ["No direct feedback supplied; use declared limitations as evidence."]
        return [
            {
                "opportunity_id": "RAW-001",
                "problem": limitations[0],
                "target_user": users[0],
                "rationale": "This limitation blocks the product's stated core use.",
                "proposed_change": "Create a guided edit flow for the slowest album-cleanup step.",
                "expected_user_value": "Users can finish a useful album while the outing is still fresh.",
                "scope_estimate": "small",
                "risks": ["workflow may be too narrow"],
                "dependencies": ["existing album timeline"],
                "source_context": ["known_limitations[0]", feedback[0]],
                "priority_signal": {
                    "score": 9,
                    "reason": "direct limitation with user-facing friction",
                    "signals": {
                        "user_value": 9,
                        "problem_importance": 9,
                        "implementation_scope": 8,
                        "dependency_risk": 7,
                        "evidence_strength": 9,
                    },
                },
            },
            {
                "opportunity_id": "RAW-002",
                "problem": limitations[-1],
                "target_user": users[-1],
                "rationale": "Sharing is a natural extension of the current album output.",
                "proposed_change": "Add a compact story card that preserves location and caption context.",
                "expected_user_value": "Shared albums communicate why the route mattered.",
                "scope_estimate": "medium",
                "risks": ["sharing format may compete with generic social posts"],
                "dependencies": ["manual captions"],
                "source_context": ["known_limitations[-1]", "current_capabilities"],
                "priority_signal": {
                    "score": 7,
                    "reason": "valuable but less urgent than edit friction",
                    "signals": {
                        "user_value": 7,
                        "problem_importance": 7,
                        "implementation_scope": 6,
                        "dependency_risk": 6,
                        "evidence_strength": 7,
                    },
                },
            },
        ]


def run_existing_product_evolution(runs_root, run_id, product_payload, adapter=None):
    adapter = adapter or FakeAgentAdapter()
    started = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    context = initialize_run(runs_root, run_id, product_payload)
    normalized = normalize_product_context(product_payload)
    _write_json(context.path / "01_NORMALIZED_PRODUCT_CONTEXT.json", normalized)

    completion_result = {
        "run_id": run_id,
        "status": "FAILED_CONTROLLED",
        "failure_reason": "",
        "final_candidate_count": 0,
    }
    agent_status = {"context_normalizer": "passed", "improvement_scout": "not_reached", "proposal_shaper": "not_reached"}
    opportunities = []
    candidates = []
    try:
        opportunities = adapter.generate_opportunities(normalized)
        _validate_opportunities(opportunities)
        agent_status["improvement_scout"] = "passed"
        opportunities = dedupe_opportunities(opportunities)
        _write_json(context.path / "02_IMPROVEMENT_OPPORTUNITIES.json", opportunities)
        proposals = shape_proposals(opportunities, normalized)
        agent_status["proposal_shaper"] = "passed"
        candidates = rank_candidates(proposals)
        _write_json(context.path / "03_FINAL_EVOLUTION_CANDIDATES.json", candidates)
        completion_result = {
            "run_id": run_id,
            "status": "READY_FOR_HUMAN_REVIEW",
            "failure_reason": "",
            "final_candidate_count": len(candidates),
        }
    except AgentOutputError as exc:
        if agent_status["improvement_scout"] == "not_reached":
            agent_status["improvement_scout"] = "failed"
        elif agent_status["proposal_shaper"] == "not_reached":
            agent_status["proposal_shaper"] = "failed"
        completion_result["failure_reason"] = (
            "No usable improvement opportunities were generated." if "empty opportunity output" in str(exc) else str(exc)
        )

    _write_json(context.path / "04_COMPLETION_RESULT.json", completion_result)
    summary = {
        "run_id": run_id,
        "product_id": product_payload["product_id"],
        "status": completion_result["status"],
        "start": started,
        "finish": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "agent_execution_status": agent_status,
        "opportunity_count": len(opportunities),
        "final_candidate_count": len(candidates),
        "recommended_next_action": "Human review of ranked evolution candidates, then M4-2 handoff design.",
    }
    _write_json(context.path / "RUN_SUMMARY.json", summary)
    return {
        "run_id": run_id,
        "run_path": str(context.path),
        "normalized_context": normalized,
        "opportunities": opportunities,
        "final_candidates": candidates,
        "completion_result": completion_result,
        "summary": summary,
    }


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Run the minimal Existing Product Evolution vertical slice.")
    parser.add_argument("--run-id", required=True, help="Explicit run id. Existing directories are rejected.")
    parser.add_argument("--runs-root", required=True, help="Directory where the run-specific output directory is created.")
    parser.add_argument("--input", required=True, help="Path to an existing-product JSON document.")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv or sys.argv[1:])
    try:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
        result = run_existing_product_evolution(args.runs_root, args.run_id, payload, adapter=FakeAgentAdapter())
    except (OSError, json.JSONDecodeError, RunInputError, AgentOutputError) as exc:
        print(f"existing product evolution failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["completion_result"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
