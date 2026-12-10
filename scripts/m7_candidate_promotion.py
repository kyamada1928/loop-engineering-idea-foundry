import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

from scripts.common_handoff import build_new_project_common_handoff
from scripts.project_bootstrapper import (
    BootstrapperError,
    create_bootstrap_plan,
    normalize_repository_name,
    prepare_live_bootstrap_trial,
)


ROOT = Path(__file__).resolve().parents[1]
M3_SCHEMA = ROOT / "schemas" / "m3-evaluation-run.schema.json"
TRUSTED_ROOT = Path("/Users/example/workplaces")
EXPECTED_OWNER = "kyamada1928"
UNKNOWN = "unknown"
ALLOWED_SELECTION_SOURCE_TRACKS = {
    "new-product-discovery",
    "human-authored-product-proposal",
}
RETURN_DEADLINE_THEATER_DEFINITION_ID = "docs/m7-3a3-return-deadline-theater-product-definition.json"
TITLE_RE = re.compile(r"Prototype-worthy candidate:\s*(?P<title>.+?)\s*\((?P<id>IDEA-[0-9]{4}-[0-9]{3,4})\)\.")
RECOVERED_CONTEXT_FIELDS = [
    "candidate_id",
    "idea_id",
    "title",
    "product_concept",
    "target_user",
    "problem_opportunity",
    "proposed_product",
    "core_user_flow",
    "implementation_scope",
    "source_theme",
    "provenance",
    "constraints",
    "risks",
    "candidate_ranking_winner_evidence",
]


class CandidatePromotionError(ValueError):
    pass


def _repo_relative(path):
    return str(Path(path).resolve(strict=False).relative_to(ROOT))


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _validate_m3_evidence(payload):
    schema = _load_json(M3_SCHEMA)
    Draft202012Validator.check_schema(schema)
    errors = sorted(Draft202012Validator(schema).iter_errors(payload), key=lambda error: list(error.path))
    if errors:
        detail = "; ".join(error.message for error in errors[:3])
        raise CandidatePromotionError(f"canonical M3 New Product evidence is schema-invalid: {detail}")
    if payload.get("evaluation_stage") != "final" or payload.get("go_no_go", {}).get("decision") != "GO":
        raise CandidatePromotionError("canonical M3 New Product evidence must be a final GO run")


def _slug(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words[:5]) or "new-product"


def _candidate_title(theme, candidate_id):
    for note in theme.get("human_judgment_notes") or []:
        match = TITLE_RE.search(note)
        if match and match.group("id") == candidate_id:
            return match.group("title")
    return UNKNOWN


def build_candidate_review_packet(source_artifact):
    source_path = Path(source_artifact)
    payload = _load_json(source_path)
    _validate_m3_evidence(payload)
    artifact_ref = _repo_relative(source_path)
    by_id = {}
    for theme in payload.get("themes", []):
        if theme.get("winner") != "multi_agent":
            continue
        for candidate_id in theme.get("prototype_candidate_ids") or []:
            title = _candidate_title(theme, candidate_id)
            candidate = by_id.setdefault(
                candidate_id,
                {
                    "candidate_id": candidate_id,
                    "idea_id": UNKNOWN,
                    "title": title,
                    "product_concept": UNKNOWN,
                    "target_user": UNKNOWN,
                    "problem_opportunity": UNKNOWN,
                    "proposed_product": UNKNOWN,
                    "implementation_scope": UNKNOWN,
                    "source_run": payload["run_id"],
                    "source_artifact": artifact_ref,
                    "source_track": "new-product-discovery",
                    "existing_productization_evaluation_evidence": [],
                    "repository_name_suggestion": normalize_repository_name(_slug(title if title != UNKNOWN else candidate_id)),
                    "unresolved_risks": [
                        "No productized-idea artifact is committed for this candidate.",
                        "No build-request/Common Handoff artifact is committed for this candidate.",
                    ],
                    "bootstrap_eligible": False,
                    "eligibility_reason": "insufficient product context for a new-project Common Handoff",
                    "source_themes": [],
                    "source_recordings": [],
                },
            )
            if candidate["title"] == UNKNOWN and title != UNKNOWN:
                candidate["title"] = title
                candidate["repository_name_suggestion"] = normalize_repository_name(_slug(title))
            candidate["source_themes"].append(theme["theme_id"])
            candidate["source_recordings"].append(theme["comparison"]["multi_agent"]["recording_path"])
            candidate["existing_productization_evaluation_evidence"].extend(theme.get("human_judgment_notes") or [])
    candidates = sorted(by_id.values(), key=lambda item: item["candidate_id"])
    if not candidates:
        raise CandidatePromotionError("no canonical M3 New Product candidates were found")
    return {
        "schema_version": 1,
        "packet_id": f"M7-3A-{payload['run_id']}-candidate-review",
        "source_system": "idea-foundry",
        "source_track": "new-product-discovery",
        "source_run": payload["run_id"],
        "source_artifact": artifact_ref,
        "schema_validation": {"schema": "m3-evaluation-run.schema.json", "status": "valid"},
        "selection_required": True,
        "repository_approval_required_after_selection": True,
        "candidates": candidates,
    }


def _source_ref(artifact_ref, *parts):
    return "#".join([artifact_ref, "/".join(str(part) for part in parts)])


def _unknown_field():
    return {"value": UNKNOWN, "provenance": []}


def _known_field(value, provenance):
    return {"value": value, "provenance": provenance}


def build_recovered_context_review_packet(source_artifact):
    source_path = Path(source_artifact)
    payload = _load_json(source_path)
    _validate_m3_evidence(payload)
    artifact_ref = _repo_relative(source_path)
    by_id = {}
    for theme_index, theme in enumerate(payload.get("themes", [])):
        if theme.get("winner") != "multi_agent":
            continue
        for candidate_id in theme.get("prototype_candidate_ids") or []:
            note_index = None
            title = UNKNOWN
            for index, note in enumerate(theme.get("human_judgment_notes") or []):
                match = TITLE_RE.search(note)
                if match and match.group("id") == candidate_id:
                    title = match.group("title")
                    note_index = index
                    break
            title_provenance = []
            if note_index is not None:
                title_provenance = [
                    _source_ref(
                        artifact_ref,
                        f"themes/{theme['theme_id']}/human_judgment_notes/{note_index}",
                    )
                ]
            record = by_id.setdefault(
                candidate_id,
                {
                    "candidate_id": candidate_id,
                    "source_run": payload["run_id"],
                    "source_artifact": artifact_ref,
                    "source_track": "new-product-discovery",
                    "titles": [],
                    "title_provenance": [],
                    "source_themes": [],
                    "source_recordings": [],
                    "winner_evidence": [],
                },
            )
            if title != UNKNOWN:
                record["titles"].append(title)
                record["title_provenance"].extend(title_provenance)
            record["source_themes"].append(theme["theme_id"])
            record["source_recordings"].append(theme["comparison"]["multi_agent"]["recording_path"])
            record["winner_evidence"].append(
                {
                    "theme_id": theme["theme_id"],
                    "winner": theme["winner"],
                    "prototype_candidate_ids": list(theme.get("prototype_candidate_ids") or []),
                    "provenance": _source_ref(artifact_ref, f"themes/{theme_index}"),
                }
            )
    candidates = []
    for candidate_id, record in sorted(by_id.items()):
        unique_titles = list(dict.fromkeys(record["titles"]))
        ambiguous = len(unique_titles) > 1
        if ambiguous:
            title_field = _unknown_field()
            identity_status = "identity_ambiguous"
            classification = "IDENTITY_AMBIGUOUS"
            reason = f"{candidate_id} appears with two different titles in separate source themes."
            identity_conclusion = "identity_ambiguous"
        else:
            title_value = unique_titles[0] if unique_titles else UNKNOWN
            title_field = _known_field(title_value, record["title_provenance"]) if title_value != UNKNOWN else _unknown_field()
            identity_status = "single_title_observed"
            classification = "NEEDS_HUMAN_PRODUCT_DEFINITION"
            reason = "Historical evidence identifies a prototype-worthy candidate but lacks productized Common Handoff fields."
            identity_conclusion = "single candidate title observed; no conflicting title evidence found"
        recovered_context = {field: _unknown_field() for field in RECOVERED_CONTEXT_FIELDS}
        recovered_context["candidate_id"] = _known_field(candidate_id, [_source_ref(artifact_ref, "themes")])
        recovered_context["title"] = title_field
        recovered_context["source_theme"] = _known_field(record["source_themes"], [_source_ref(artifact_ref, "themes")])
        recovered_context["provenance"] = _known_field(record["source_recordings"], [_source_ref(artifact_ref, "themes")])
        recovered_context["candidate_ranking_winner_evidence"] = _known_field(
            record["winner_evidence"],
            [_source_ref(artifact_ref, "themes")],
        )
        unknowns = [field for field, value in recovered_context.items() if value["value"] == UNKNOWN]
        candidates.append(
            {
                "candidate_id": candidate_id,
                "recovered_context": recovered_context,
                "unresolved_unknowns": unknowns,
                "source_run": record["source_run"],
                "source_artifact": record["source_artifact"],
                "source_track": record["source_track"],
                "source_themes": record["source_themes"],
                "source_recordings": record["source_recordings"],
                "identity_status": identity_status,
                "identity_resolution": {
                    "conclusion": identity_conclusion,
                    "observed_titles": unique_titles,
                    "evidence": record["title_provenance"],
                },
                "productization_evidence": {
                    "productized_idea_artifact_found": False,
                    "build_request_or_common_handoff_found": False,
                    "source_backed_fields_only": True,
                },
                "common_handoff_readiness": {
                    "product_identity": not ambiguous and title_field["value"] != UNKNOWN,
                    "objective": False,
                    "acceptance_criteria": False,
                    "out_of_scope": False,
                    "risks": False,
                    "source_traceability": True,
                    "repository_intent": False,
                    "requires_human_product_definition": True,
                },
                "minimum_human_product_definition_questions": [
                    "What exact product objective should be promoted from the historical candidate?",
                    "What source-backed acceptance criteria define the first valid build?",
                    "What should be explicitly out of scope for the first build?",
                    "What repository intent should be approved separately from candidate selection?",
                ],
                "bootstrap_eligible": False,
                "classification": classification,
                "reason": reason,
            }
        )
    if not candidates:
        raise CandidatePromotionError("no canonical M3 New Product candidates were found")
    return {
        "schema_version": 1,
        "packet_id": f"M7-3A2-{payload['run_id']}-recovered-context-review",
        "source_system": "idea-foundry",
        "source_track": "new-product-discovery",
        "source_run": payload["run_id"],
        "source_artifact": artifact_ref,
        "historical_source_artifacts_read_only": True,
        "source_artifact_availability": {
            "requested_historical_run_paths_present": False,
            "committed_m3_evaluation_copy_used": artifact_ref,
        },
        "selection_required": True,
        "repository_approval_required_after_selection": True,
        "human_decision_boundary": {
            "candidate_selection": "human_only",
            "repository_approval_implied_by_selection": False,
            "human_product_definition_must_be_recorded_separately": True,
        },
        "external_mutation_flags": {
            "github_repository_created": False,
            "local_directory_created": False,
            "scaffold_written": False,
            "fleet_state_altered": False,
            "initial_issue_created": False,
        },
        "candidates": candidates,
        "next_gate": "human_product_definition_gate",
        "overall_classification": "M7_HUMAN_PRODUCT_DEFINITION_REQUIRED",
    }


def _require_review_packet(packet):
    if not isinstance(packet, dict) or packet.get("source_track") not in ALLOWED_SELECTION_SOURCE_TRACKS:
        raise CandidatePromotionError(
            "human selection must use a canonical New Product review packet "
            f"with source_track in {sorted(ALLOWED_SELECTION_SOURCE_TRACKS)}"
        )
    if not packet.get("selection_required"):
        raise CandidatePromotionError("human candidate selection boundary is missing")
    return packet


def _candidate_by_id(packet, candidate_id):
    for candidate in packet.get("candidates") or []:
        if candidate.get("candidate_id") == candidate_id:
            return candidate
    raise CandidatePromotionError("selected candidate is not present in the review packet")


def record_human_candidate_selection(packet, *, selected_candidate_id, selected_by, selection_evidence_id=None):
    packet = _require_review_packet(packet)
    candidate = _candidate_by_id(packet, selected_candidate_id)
    if candidate.get("source_track") != packet.get("source_track"):
        if packet.get("source_track") == "new-product-discovery":
            raise CandidatePromotionError("selected candidate must come from New Product Discovery")
        raise CandidatePromotionError("selected candidate source_track does not match packet")
    return {
        "selection_type": "human_candidate_selection",
        "selected_candidate_id": selected_candidate_id,
        "selected_by": _require_text("selected_by", selected_by),
        "selection_evidence_id": selection_evidence_id or f"{packet['packet_id']}#human-selection",
        "source_run": packet["source_run"],
        "source_artifact": packet["source_artifact"],
        "repository_approval_implied": False,
    }


def _require_text(name, value):
    if not isinstance(value, str) or not value.strip():
        raise CandidatePromotionError(f"{name} is required")
    return value.strip()


def _require_source_list(candidate, key):
    value = candidate.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise CandidatePromotionError("insufficient product context for selected candidate")
    return value


def _build_request_from_candidate(packet, candidate, selection, live_work_item_id):
    if not candidate.get("bootstrap_eligible"):
        raise CandidatePromotionError("insufficient product context for selected candidate")
    try:
        repository_name = normalize_repository_name(candidate.get("repository_name_suggestion"))
    except BootstrapperError as exc:
        raise CandidatePromotionError(str(exc)) from exc
    return {
        "product_id": candidate["candidate_id"],
        "source_idea_id": candidate["candidate_id"],
        "source_run": packet["source_run"],
        "title": _require_text("title", candidate.get("title")),
        "target_repository": f"{EXPECTED_OWNER}/{repository_name}",
        "repository_intent": f"{EXPECTED_OWNER}/{repository_name}",
        "implementation_phase": "controlled bootstrap MVP",
        "objective": _require_text("proposed product", candidate.get("proposed_product")),
        "acceptance_criteria": _require_source_list(candidate, "acceptance_criteria"),
        "out_of_scope": _require_source_list(candidate, "out_of_scope"),
        "technical_constraints": _require_source_list(candidate, "technical_risks"),
        "risks": _require_source_list(candidate, "technical_risks"),
        "dependencies": [],
        "source_documents": [packet["source_artifact"]],
        "unresolved_questions": candidate.get("unresolved_risks") or [],
        "work_item_id": live_work_item_id,
        "human_candidate_selection": selection,
    }


def build_return_deadline_theater_product_definition():
    return {
        "schema_version": 1,
        "artifact_id": RETURN_DEADLINE_THEATER_DEFINITION_ID,
        "historical_source_evidence": {
            "source_system": "idea-foundry",
            "source_track": "new-product-discovery",
            "source_run": "m3-final-2026-08-13-001",
            "source_artifact": "docs/m3-evaluation/m3-final-2026-08-13-001-comparison.json",
            "candidate_id": "IDEA-2026-003",
            "historical_title": "Recombined: Return Deadline Theater",
            "historical_evidence_conclusion": "prototype-worthy only",
        },
        "human_selection": {
            "observed": True,
            "candidate_id": "IDEA-2026-003",
            "historical_title": "Recombined: Return Deadline Theater",
            "purpose": "controlled M7 Project Bootstrapper live-trial product",
            "repository_approval_implied": False,
        },
        "human_product_definition": {
            "provenance": "human-authored",
            "candidate_id": "IDEA-2026-003",
            "product_purpose": "This product is primarily selected as the controlled live test vehicle for the M7 Project Bootstrapper E2E. Product quality / commercial viability is not being claimed by this trial.",
            "product_concept": "A small web application that helps a user manage product return deadlines and the practical tasks required before a return can actually be completed. The key idea is not only displaying a deadline date, but representing the remaining real-world return actions before the deadline expires.",
            "target_user": "A consumer who buys products online and sometimes needs to return them, but may delay or forget practical return steps until the deadline becomes difficult to meet.",
            "problem": "A return deadline may be known, but completing a return often requires multiple practical actions that are not managed as a small deadline-driven workflow.",
            "v1_objective": "Create a minimal web application where a user can register a return candidate, see its return deadline and remaining time, manage a simple return-task flow, and mark the item as Returned or Kept.",
            "acceptance_criteria": [
                "A user can add a return candidate with product name, store / source, purchase date, and return deadline or return-window information.",
                "The application displays the effective return deadline.",
                "The application displays the number of days remaining until the deadline.",
                "A return candidate has a small checklist / task flow representing the practical steps required before return completion.",
                "Active return candidates can be ordered by urgency / nearest deadline.",
                "A user can mark an item as Returned or Kept.",
                "Returned / Kept items no longer appear in the active return list and remain inspectable as history.",
                "Application state survives a normal browser reload using an appropriate simple persistence mechanism for the first implementation.",
                "Core domain logic is covered by tests for deadline / remaining-time calculation, urgency ordering or classification, and terminal Returned / Kept state behavior.",
            ],
            "out_of_scope": [
                "Amazon API integration",
                "automatic EC-site integration",
                "email purchase extraction",
                "receipt OCR",
                "native mobile application",
                "push notifications",
                "user accounts",
                "cloud synchronization",
                "payment functionality",
                "AI return recommendations",
                "multi-user collaboration",
            ],
            "risks": [
                "The trial validates the M7 bootstrap path, not commercial viability.",
                "Deadline calculations and terminal item states need precise tests to avoid misleading urgency displays.",
            ],
        },
        "repository_intent": {
            "owner": EXPECTED_OWNER,
            "repository": "return-deadline-theater",
            "full_name": f"{EXPECTED_OWNER}/return-deadline-theater",
            "local_path": "/Users/example/workplaces/return-deadline-theater",
            "creation_approval": "pending",
        },
    }


def _definition_build_request(definition, live_work_item_id):
    historical = definition["historical_source_evidence"]
    human = definition["human_product_definition"]
    repository = definition["repository_intent"]
    if historical["candidate_id"] != human["candidate_id"]:
        raise CandidatePromotionError("human product definition candidate does not match historical evidence")
    repository_name = normalize_repository_name(repository["repository"])
    if repository["owner"] != EXPECTED_OWNER or repository_name != "return-deadline-theater":
        raise CandidatePromotionError("repository intent does not match controlled M7 trial")
    return {
        "product_id": historical["candidate_id"],
        "source_idea_id": historical["candidate_id"],
        "source_run": historical["source_run"],
        "title": historical["historical_title"],
        "target_repository": repository["full_name"],
        "repository_intent": repository["full_name"],
        "implementation_phase": "controlled bootstrap MVP",
        "objective": human["v1_objective"],
        "acceptance_criteria": list(human["acceptance_criteria"]),
        "out_of_scope": list(human["out_of_scope"]),
        "technical_constraints": list(human["risks"]),
        "risks": list(human["risks"]),
        "dependencies": [],
        "source_documents": [historical["source_artifact"], definition["artifact_id"]],
        "work_item_id": live_work_item_id,
    }


def promote_human_defined_candidate(
    packet,
    *,
    selection,
    product_definition,
    common_handoff_work_item_id="M7-3A3-IDEA-2026-003-COMMON-HANDOFF",
    live_bootstrap_work_item_id="M7-3A3-IDEA-2026-003-BOOTSTRAP",
    trial_id="M7-3A3-IDEA-2026-003-TRIAL",
    trusted_root=TRUSTED_ROOT,
    repository_exists=False,
):
    packet = _require_review_packet(packet)
    selected_id = _require_text("selected_candidate_id", selection.get("selected_candidate_id"))
    candidate = _candidate_by_id(packet, selected_id)
    definition_candidate = product_definition["historical_source_evidence"]["candidate_id"]
    if candidate["candidate_id"] != definition_candidate:
        raise CandidatePromotionError("human product definition does not match selected candidate")
    if selection.get("repository_approval_implied") is not False:
        raise CandidatePromotionError("candidate selection must not imply repository approval")
    build_request = _definition_build_request(product_definition, live_bootstrap_work_item_id)
    handoff = build_new_project_common_handoff(
        build_request,
        work_item_id=common_handoff_work_item_id,
        selected_idea_id=selected_id,
    )
    try:
        plan = create_bootstrap_plan(handoff, trusted_root=trusted_root, repository_exists=repository_exists)
        trial = prepare_live_bootstrap_trial(plan, trial_id=trial_id, live_work_item_id=live_bootstrap_work_item_id)
    except BootstrapperError as exc:
        raise CandidatePromotionError(str(exc)) from exc
    trial["human_candidate_selection"] = dict(selection)
    trial["human_candidate_selection_observed"] = True
    trial["human_product_definition_identity"] = product_definition["artifact_id"]
    trial["repository_approval"] = "pending"
    trial["local_scaffold_status"] = "not_created"
    trial["fleet_status"] = "not_observed / not_active"
    trial["observed_fleet_status"] = "not_observed / not_active"
    trial["github_repository_identity"] = None
    trial["initial_issue_eligible"] = False
    trial["safety"]["fleet_active_inferred"] = False
    trial["safety"]["agent_ready_added"] = False
    trial["safety"]["automatic_merge"] = False
    return {"common_handoff": handoff, "bootstrap_plan": plan, "live_trial": trial}


def prepare_selected_candidate_bootstrap(
    packet,
    *,
    selection,
    common_handoff_work_item_id="M7-3A-COMMON-HANDOFF-001",
    live_bootstrap_work_item_id="M7-3A-LIVE-BOOTSTRAP-001",
    trial_id="m7-3a-controlled-bootstrap",
    trusted_root=TRUSTED_ROOT,
    repository_exists=False,
):
    packet = _require_review_packet(packet)
    if not selection:
        raise CandidatePromotionError("human candidate selection is required")
    selected_id = _require_text("selected_candidate_id", selection.get("selected_candidate_id"))
    candidate = _candidate_by_id(packet, selected_id)
    build_request = _build_request_from_candidate(packet, candidate, selection, live_bootstrap_work_item_id)
    handoff = build_new_project_common_handoff(
        build_request,
        work_item_id=common_handoff_work_item_id,
        selected_idea_id=selected_id,
    )
    try:
        plan = create_bootstrap_plan(handoff, trusted_root=trusted_root, repository_exists=repository_exists)
        trial = prepare_live_bootstrap_trial(plan, trial_id=trial_id, live_work_item_id=live_bootstrap_work_item_id)
    except BootstrapperError as exc:
        raise CandidatePromotionError(str(exc)) from exc
    trial["human_candidate_selection"] = dict(selection)
    trial["repository_approval"] = "pending"
    trial["local_scaffold_status"] = "not_created"
    trial["fleet_status"] = "not_observed / pending"
    trial["github_repository_identity"] = None
    return {"common_handoff": handoff, "bootstrap_plan": plan, "live_trial": trial}
