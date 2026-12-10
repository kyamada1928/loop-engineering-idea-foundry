#!/usr/bin/env python3
import argparse
import fcntl
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PROPOSAL_SCHEMA = ROOT / "schemas" / "human-authored-product-proposal.schema.json"
CANDIDATE_SCHEMA = ROOT / "schemas" / "human-authored-new-product-candidate.schema.json"
DEFAULT_REGISTRY = ROOT / "docs" / "new-product-candidate-registry.json"
CANDIDATE_ID_RE = re.compile(r"IDEA-([0-9]{4})-([0-9]{3,4})")
# D-021 identity sources: committed JSON evidence and fixture examples only.
IDENTITY_SCAN_RELATIVE_ROOTS = ("docs", "schemas/examples")
SKIP_DIR_NAMES = {".git", ".venv", ".pytest_cache", "old", "runs", "state", "__pycache__", ".local"}
UNKNOWN = "unknown"
HUMAN_SOURCE_TYPE = "human-authored-product-proposal"
HUMAN_SOURCE_TRACK = "human-authored-product-proposal"


class HumanProposalIngressError(ValueError):
    pass


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json_atomic(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def _schema_errors(schema_path, payload):
    schema = _load_json(schema_path)
    Draft202012Validator.check_schema(schema)
    return sorted(Draft202012Validator(schema).iter_errors(payload), key=lambda error: list(error.path))


def _require_text(name, value):
    if not isinstance(value, str) or not value.strip():
        raise HumanProposalIngressError(f"{name} is required")
    return value.strip()


def validate_human_authored_proposal(payload):
    if not isinstance(payload, dict):
        raise HumanProposalIngressError("proposal must be an object")
    errors = _schema_errors(PROPOSAL_SCHEMA, payload)
    if errors:
        first = errors[0]
        field = str(first.path[0]) if first.path else "proposal"
        raise HumanProposalIngressError(f"{field}: {first.message}")
    _require_text("title", payload.get("title"))
    _require_text("source_document", payload.get("source_document"))
    _require_text("submitted_by", payload.get("submitted_by"))
    _require_text("summary", payload.get("summary"))
    submitted_at = _require_text("submitted_at", payload.get("submitted_at"))
    try:
        datetime.fromisoformat(submitted_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HumanProposalIngressError("submitted_at is not a valid timestamp") from exc
    if payload.get("source_type") != HUMAN_SOURCE_TYPE:
        raise HumanProposalIngressError("source_type must be human-authored-product-proposal")
    return payload


def identity_scan_roots(scan_root=None):
    """Return directories/files whose JSON may reserve IDEA-* identities (D-021)."""
    if scan_root is not None:
        return [Path(scan_root)]
    return [ROOT / relative for relative in IDENTITY_SCAN_RELATIVE_ROOTS]


def collect_existing_candidate_ids(scan_root=None):
    ids = set()
    for root in identity_scan_roots(scan_root):
        if not root.exists():
            continue
        if root.is_file():
            paths = [root] if root.suffix == ".json" else []
        else:
            paths = [
                path
                for path in root.rglob("*.json")
                if not any(part in SKIP_DIR_NAMES for part in path.relative_to(root).parts)
            ]
        for path in paths:
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            ids.update(match.group(0) for match in CANDIDATE_ID_RE.finditer(text))
    return ids


def allocate_candidate_id(reserved_ids, submitted_at):
    year = datetime.fromisoformat(submitted_at.replace("Z", "+00:00")).year
    used = set()
    for item in reserved_ids:
        match = CANDIDATE_ID_RE.fullmatch(str(item))
        if match and int(match.group(1)) == year:
            used.add(int(match.group(2)))
    number = 1
    while number in used:
        number += 1
    if number <= 999:
        return f"IDEA-{year}-{number:03d}"
    return f"IDEA-{year}-{number:04d}"


def _empty_registry():
    return {"schema_version": 1, "allocations": []}


def _load_registry(path):
    path = Path(path)
    if not path.exists():
        return _empty_registry()
    try:
        payload = _load_json(path)
    except (OSError, json.JSONDecodeError) as exc:
        raise HumanProposalIngressError("candidate registry is malformed") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise HumanProposalIngressError("candidate registry is malformed")
    allocations = payload.get("allocations")
    if not isinstance(allocations, list):
        raise HumanProposalIngressError("candidate registry is malformed")
    for item in allocations:
        if not isinstance(item, dict):
            raise HumanProposalIngressError("candidate registry is malformed")
        for key in ("candidate_id", "artifact_id", "source_document", "source_type", "title"):
            if not isinstance(item.get(key), str) or not item.get(key).strip():
                raise HumanProposalIngressError("candidate registry is malformed")
    return {"schema_version": 1, "allocations": list(allocations)}


def _artifact_id(output_path):
    output_path = Path(output_path).resolve()
    try:
        return str(output_path.relative_to(ROOT))
    except ValueError:
        return str(output_path)


def _candidate_payload(proposal, candidate_id, artifact_id):
    return {
        "schema_version": 1,
        "artifact_id": artifact_id,
        "candidate_id": candidate_id,
        "source_type": HUMAN_SOURCE_TYPE,
        "source_system": "idea-foundry",
        "source_track": HUMAN_SOURCE_TRACK,
        "source_run": f"human-proposal-{candidate_id}",
        "title": proposal["title"].strip(),
        "summary": proposal["summary"].strip(),
        "provenance": {
            "source_document": proposal["source_document"].strip(),
            "submitted_by": proposal["submitted_by"].strip(),
            "submitted_at": proposal["submitted_at"].strip(),
        },
        "bootstrap_eligible": False,
        "eligibility_reason": "human-authored proposal ingress does not grant product definition or bootstrap eligibility",
        "product_selection_status": "pending",
        "repository_creation_approved": False,
        "agent_ready_allowed": False,
        "repository_approval_implied": False,
        "idea_id": UNKNOWN,
        "product_concept": UNKNOWN,
        "target_user": UNKNOWN,
        "problem_opportunity": UNKNOWN,
        "proposed_product": UNKNOWN,
        "implementation_scope": UNKNOWN,
        "unresolved_risks": [
            "Human-authored proposal has not completed product definition.",
            "No Common Handoff artifact is committed for this candidate.",
        ],
    }


def _proposal_matches_candidate(proposal, candidate):
    if not isinstance(candidate, dict):
        return False
    provenance = candidate.get("provenance") or {}
    return (
        candidate.get("source_type") == HUMAN_SOURCE_TYPE
        and candidate.get("source_track") == HUMAN_SOURCE_TRACK
        and candidate.get("title") == proposal["title"].strip()
        and candidate.get("summary") == proposal["summary"].strip()
        and provenance.get("source_document") == proposal["source_document"].strip()
        and provenance.get("submitted_by") == proposal["submitted_by"].strip()
        and provenance.get("submitted_at") == proposal["submitted_at"].strip()
    )


def _allocation_for_artifact(registry, artifact_id):
    matches = [item for item in registry["allocations"] if item.get("artifact_id") == artifact_id]
    if len(matches) > 1:
        raise HumanProposalIngressError("registry maps one artifact_id to multiple candidate_id values")
    return matches[0] if matches else None


def _allocation_for_candidate(registry, candidate_id):
    matches = [item for item in registry["allocations"] if item.get("candidate_id") == candidate_id]
    if len(matches) > 1:
        raise HumanProposalIngressError("registry maps one candidate_id to multiple allocations")
    return matches[0] if matches else None


def _allocation_for_source_document(registry, source_document):
    matches = [
        item
        for item in registry["allocations"]
        if item.get("source_document") == source_document and item.get("source_type") == HUMAN_SOURCE_TYPE
    ]
    if len(matches) > 1:
        raise HumanProposalIngressError("registry maps one source_document to multiple allocations")
    return matches[0] if matches else None


def _validate_candidate_payload(candidate):
    errors = _schema_errors(CANDIDATE_SCHEMA, candidate)
    if errors:
        raise HumanProposalIngressError(f"canonical candidate is schema-invalid: {errors[0].message}")
    return candidate


def _make_allocation(candidate, allocated_at=None):
    return {
        "allocated_at": allocated_at
        or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "artifact_id": candidate["artifact_id"],
        "candidate_id": candidate["candidate_id"],
        "source_document": candidate["provenance"]["source_document"],
        "source_type": HUMAN_SOURCE_TYPE,
        "title": candidate["title"],
    }


def _result(candidate, output_path, registry_path, *, replayed=False, repaired=False):
    return {
        "candidate": candidate,
        "output_path": Path(output_path),
        "registry_path": Path(registry_path),
        "replayed": replayed,
        "repaired": repaired,
    }


def ingest_human_authored_proposal(
    payload,
    *,
    output_path,
    registry_path,
    reserved_ids=None,
    scan_root=None,
):
    proposal = validate_human_authored_proposal(payload)
    output_path = Path(output_path)
    registry_path = Path(registry_path)
    artifact_id = _artifact_id(output_path)
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(registry_path) + ".lock")
    with open(lock_path, "a+", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            registry = _load_registry(registry_path)
            by_artifact = _allocation_for_artifact(registry, artifact_id)
            by_source = _allocation_for_source_document(registry, proposal["source_document"].strip())
            output_exists = output_path.exists()

            if by_source is not None and by_source.get("artifact_id") != artifact_id:
                raise HumanProposalIngressError(
                    "source_document is already allocated to a different candidate artifact"
                )

            if output_exists:
                try:
                    existing = _load_json(output_path)
                except (OSError, json.JSONDecodeError) as exc:
                    raise HumanProposalIngressError("existing candidate artifact is unreadable") from exc
                if not _proposal_matches_candidate(proposal, existing):
                    raise HumanProposalIngressError(
                        "output path already contains a different candidate; refusing overwrite"
                    )
                if existing.get("artifact_id") not in {None, artifact_id} and existing.get("artifact_id") != artifact_id:
                    raise HumanProposalIngressError("existing candidate artifact_id does not match output path")
                # Normalize artifact_id to this output path for comparison/repair.
                existing = dict(existing)
                existing["artifact_id"] = artifact_id
                _validate_candidate_payload(existing)
                if by_artifact is None:
                    if _allocation_for_candidate(registry, existing["candidate_id"]) is not None:
                        raise HumanProposalIngressError(
                            "existing candidate_id is already allocated to a different artifact"
                        )
                    registry["allocations"] = list(registry["allocations"]) + [_make_allocation(existing)]
                    _write_json_atomic(registry_path, registry)
                    return _result(existing, output_path, registry_path, repaired=True)
                if by_artifact["candidate_id"] != existing["candidate_id"]:
                    raise HumanProposalIngressError("registry and candidate artifact disagree on candidate_id")
                if by_artifact["source_document"] != existing["provenance"]["source_document"]:
                    raise HumanProposalIngressError("registry and candidate artifact disagree on provenance")
                return _result(existing, output_path, registry_path, replayed=True)

            if by_artifact is not None:
                # Registry claimed this artifact but the candidate file is missing: repair if proposal matches.
                reserved = set(reserved_ids or ())
                reserved.update(collect_existing_candidate_ids(scan_root))
                reserved.update(
                    item.get("candidate_id")
                    for item in registry["allocations"]
                    if isinstance(item, dict) and item.get("candidate_id")
                )
                candidate = _candidate_payload(proposal, by_artifact["candidate_id"], artifact_id)
                if (
                    by_artifact["title"] != candidate["title"]
                    or by_artifact["source_document"] != candidate["provenance"]["source_document"]
                ):
                    raise HumanProposalIngressError(
                        "registry claim for artifact_id does not match this proposal; refusing rewrite"
                    )
                _validate_candidate_payload(candidate)
                _write_json_atomic(output_path, candidate)
                return _result(candidate, output_path, registry_path, repaired=True)

            reserved = set(reserved_ids or ())
            reserved.update(collect_existing_candidate_ids(scan_root))
            reserved.update(
                item.get("candidate_id")
                for item in registry["allocations"]
                if isinstance(item, dict) and item.get("candidate_id")
            )
            candidate_id = allocate_candidate_id(reserved, proposal["submitted_at"])
            if candidate_id in reserved:
                raise HumanProposalIngressError("allocated candidate_id collides with an existing id")
            if _allocation_for_candidate(registry, candidate_id) is not None:
                raise HumanProposalIngressError("allocated candidate_id collides with an existing id")
            candidate = _candidate_payload(proposal, candidate_id, artifact_id)
            _validate_candidate_payload(candidate)
            allocation = _make_allocation(candidate)
            registry["allocations"] = list(registry["allocations"]) + [allocation]
            # Claim identity in the registry first, then publish the candidate artifact.
            _write_json_atomic(registry_path, registry)
            try:
                _write_json_atomic(output_path, candidate)
            except OSError as exc:
                # Leave the registry claim; a matching re-run repairs the missing candidate file.
                raise HumanProposalIngressError(
                    "registry claim succeeded but candidate artifact write failed; re-run with the same "
                    "proposal and output path to repair"
                ) from exc
            return _result(candidate, output_path, registry_path)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def build_human_authored_candidate_review_packet(candidate):
    if not isinstance(candidate, dict) or candidate.get("source_track") != HUMAN_SOURCE_TRACK:
        raise HumanProposalIngressError("review packet requires a human-authored New Product candidate")
    candidate_id = _require_text("candidate_id", candidate.get("candidate_id"))
    source_artifact = _require_text("artifact_id", candidate.get("artifact_id"))
    return {
        "schema_version": 1,
        "packet_id": f"HUMAN-PROPOSAL-{candidate_id}-candidate-review",
        "source_system": "idea-foundry",
        "source_track": HUMAN_SOURCE_TRACK,
        "source_run": _require_text("source_run", candidate.get("source_run")),
        "source_artifact": source_artifact,
        "selection_required": True,
        "repository_approval_required_after_selection": True,
        "repository_approval_implied_by_selection": False,
        "promotion_status": "awaiting_explicit_human_candidate_selection",
        "candidates": [
            {
                "candidate_id": candidate_id,
                "title": _require_text("title", candidate.get("title")),
                "source_track": HUMAN_SOURCE_TRACK,
                "source_type": HUMAN_SOURCE_TYPE,
                "source_run": candidate.get("source_run"),
                "source_artifact": source_artifact,
                "bootstrap_eligible": False,
                "eligibility_reason": candidate.get("eligibility_reason"),
                "idea_id": candidate.get("idea_id", UNKNOWN),
                "product_concept": candidate.get("product_concept", UNKNOWN),
                "target_user": candidate.get("target_user", UNKNOWN),
                "problem_opportunity": candidate.get("problem_opportunity", UNKNOWN),
                "proposed_product": candidate.get("proposed_product", UNKNOWN),
                "implementation_scope": candidate.get("implementation_scope", UNKNOWN),
                "unresolved_risks": list(candidate.get("unresolved_risks") or []),
            }
        ],
    }


def register_candidate_selection_decision(
    candidate,
    *,
    decision_id,
    source_run,
    work_item_id,
    human_actor,
    observed_at,
    result="selected",
):
    candidate_id = _require_text("candidate_id", candidate.get("candidate_id"))
    return {
        "schema_version": 1,
        "decision_id": _require_text("decision_id", decision_id),
        "decision_type": "new_product_candidate_selection",
        "result": result,
        "target": {
            "track": "new-product",
            "candidate_id": candidate_id,
            "product_id": candidate_id,
        },
        "candidate": {
            "candidate_id": candidate_id,
            "title": _require_text("title", candidate.get("title")),
            "source_type": HUMAN_SOURCE_TYPE,
        },
        "human_actor": human_actor,
        "source_run": _require_text("source_run", source_run),
        "work_item_id": _require_text("work_item_id", work_item_id),
        "observed_at": _require_text("observed_at", observed_at),
        "provenance": {
            "source_type": HUMAN_SOURCE_TYPE,
            "source_document": (candidate.get("provenance") or {}).get("source_document"),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Validate a human-authored product proposal and emit a canonical New Product Candidate JSON artifact."
    )
    parser.add_argument("--proposal", required=True, help="Path to the human-authored proposal JSON.")
    parser.add_argument("--output", required=True, help="Path to write the canonical candidate JSON.")
    parser.add_argument(
        "--registry",
        default=str(DEFAULT_REGISTRY),
        help="Path to the candidate ID allocation registry JSON.",
    )
    parser.add_argument(
        "--scan-root",
        default=None,
        help=(
            "Optional override root used to reserve IDEA-YYYY-NNN identifiers. "
            "Default D-021 policy scans docs/ and schemas/examples/ JSON only."
        ),
    )
    args = parser.parse_args(argv)
    proposal = _load_json(args.proposal)
    result = ingest_human_authored_proposal(
        proposal,
        output_path=args.output,
        registry_path=args.registry,
        scan_root=args.scan_root,
    )
    print(
        json.dumps(
            {
                "candidate_id": result["candidate"]["candidate_id"],
                "output": str(result["output_path"]),
                "source_type": result["candidate"]["source_type"],
                "bootstrap_eligible": result["candidate"]["bootstrap_eligible"],
                "replayed": result.get("replayed", False),
                "repaired": result.get("repaired", False),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except HumanProposalIngressError as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        raise SystemExit(2)
