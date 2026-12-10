import json
from pathlib import Path

import pytest

from scripts.human_proposal_ingress import (
    HUMAN_SOURCE_TYPE,
    HumanProposalIngressError,
    allocate_candidate_id,
    build_human_authored_candidate_review_packet,
    collect_existing_candidate_ids,
    ingest_human_authored_proposal,
    register_candidate_selection_decision,
)
from scripts.m7_candidate_promotion import (
    CandidatePromotionError,
    build_candidate_review_packet,
    prepare_selected_candidate_bootstrap,
    record_human_candidate_selection,
)
from scripts.product_decisions import validate_decision
from scripts.validate_json import main as validate_json_main


ROOT = Path(__file__).resolve().parents[1]
FINAL_COMPARISON = ROOT / "docs" / "m3-evaluation" / "m3-final-2026-08-13-001-comparison.json"
HISTORICAL_FIXTURE_IDS = {
    "IDEA-2026-001",
    "IDEA-2026-003",
    "IDEA-2026-004",
    "IDEA-2026-007",
    "IDEA-2026-008",
    "IDEA-2026-009",
}


def proposal_payload(**overrides):
    payload = {
        "source_type": "human-authored-product-proposal",
        "title": "Example Human Product",
        "source_document": "docs/example-human-product-proposal.md",
        "submitted_by": "human",
        "submitted_at": "2026-09-14T00:00:00Z",
        "summary": "Generic human-authored product proposal fixture for schema and ingress contract tests.",
    }
    payload.update(overrides)
    return payload


def ingest(tmp_path, payload=None, *, reserved_ids=None, registry=None, output=None, scan_root=None):
    output_path = output or (tmp_path / "candidate.json")
    registry_path = registry or (tmp_path / "registry.json")
    return ingest_human_authored_proposal(
        payload or proposal_payload(),
        output_path=output_path,
        registry_path=registry_path,
        reserved_ids=reserved_ids,
        scan_root=scan_root if scan_root is not None else (tmp_path / "empty-scan"),
    )


def test_human_authored_proposal_creates_canonical_candidate(tmp_path):
    result = ingest(tmp_path)

    candidate = result["candidate"]
    assert candidate["schema_version"] == 1
    assert candidate["candidate_id"].startswith("IDEA-2026-")
    assert candidate["source_type"] == "human-authored-product-proposal"
    assert candidate["source_track"] == "human-authored-product-proposal"
    assert candidate["bootstrap_eligible"] is False
    assert candidate["product_selection_status"] == "pending"
    assert candidate["repository_creation_approved"] is False
    assert candidate["agent_ready_allowed"] is False
    assert candidate["repository_approval_implied"] is False
    assert result["output_path"].is_file()
    saved = json.loads(result["output_path"].read_text(encoding="utf-8"))
    assert saved["candidate_id"] == candidate["candidate_id"]


def test_allocated_id_skips_existing_canonical_ids(tmp_path):
    result = ingest(
        tmp_path,
        reserved_ids={"IDEA-2026-001", "IDEA-2026-003", "IDEA-2026-004", "IDEA-2026-007", "IDEA-2026-008"},
    )

    assert result["candidate"]["candidate_id"] == "IDEA-2026-002"


def test_second_allocation_does_not_reuse_registry_id(tmp_path):
    first = ingest(tmp_path, reserved_ids={"IDEA-2026-001"})
    second = ingest(
        tmp_path,
        proposal_payload(
            title="Second Human Proposal",
            source_document="docs/example-human-product-proposal-2.md",
            summary="Another human-authored proposal.",
        ),
        reserved_ids={"IDEA-2026-001"},
        registry=tmp_path / "registry.json",
        output=tmp_path / "candidate-2.json",
    )

    assert first["candidate"]["candidate_id"] != second["candidate"]["candidate_id"]
    assert second["candidate"]["candidate_id"] == "IDEA-2026-003"


def test_invalid_proposal_fails_closed(tmp_path):
    with pytest.raises(HumanProposalIngressError, match="title"):
        ingest(tmp_path, proposal_payload(title=""))


def test_unknown_source_type_fails_closed(tmp_path):
    with pytest.raises(HumanProposalIngressError, match="source_type"):
        ingest(tmp_path, proposal_payload(source_type="new-product-discovery"))


def test_hard_coded_candidate_id_is_rejected(tmp_path):
    payload = proposal_payload()
    payload["candidate_id"] = "IDEA-2026-999"
    with pytest.raises(HumanProposalIngressError, match="additional|candidate_id"):
        ingest(tmp_path, payload)


def test_provenance_preserves_source_document_and_source_type(tmp_path):
    candidate = ingest(tmp_path)["candidate"]

    assert candidate["source_type"] == "human-authored-product-proposal"
    assert candidate["provenance"]["source_document"] == "docs/example-human-product-proposal.md"
    assert candidate["provenance"]["submitted_by"] == "human"
    assert candidate["provenance"]["submitted_at"] == "2026-09-14T00:00:00Z"


def test_ingress_does_not_grant_bootstrap_or_agent_ready(tmp_path):
    candidate = ingest(tmp_path)["candidate"]

    assert candidate["bootstrap_eligible"] is False
    assert candidate["repository_creation_approved"] is False
    assert candidate["agent_ready_allowed"] is False
    assert candidate["product_selection_status"] == "pending"


def test_human_authored_candidate_is_distinct_from_m3_source_track(tmp_path):
    candidate = ingest(tmp_path)["candidate"]
    packet = build_candidate_review_packet(FINAL_COMPARISON)
    m3_ids = {item["candidate_id"] for item in packet["candidates"]}

    assert candidate["source_track"] != "new-product-discovery"
    assert candidate["source_type"] == "human-authored-product-proposal"
    assert all(item["source_track"] == "new-product-discovery" for item in packet["candidates"])
    assert candidate["candidate_id"] not in m3_ids or candidate["source_track"] != "new-product-discovery"


def test_existing_m3_candidate_review_packet_is_unchanged():
    packet = build_candidate_review_packet(FINAL_COMPARISON)

    assert packet["source_track"] == "new-product-discovery"
    assert {item["candidate_id"] for item in packet["candidates"]} == {"IDEA-2026-003", "IDEA-2026-004"}
    assert all(item["bootstrap_eligible"] is False for item in packet["candidates"])


def test_human_authored_candidate_can_enter_existing_selection_flow(tmp_path):
    candidate = ingest(tmp_path)["candidate"]
    packet = build_human_authored_candidate_review_packet(candidate)

    selection = record_human_candidate_selection(
        packet,
        selected_candidate_id=candidate["candidate_id"],
        selected_by="human-operator",
    )

    assert packet["source_track"] == "human-authored-product-proposal"
    assert packet["selection_required"] is True
    assert packet["repository_approval_required_after_selection"] is True
    assert selection["selected_candidate_id"] == candidate["candidate_id"]
    assert selection["repository_approval_implied"] is False


def test_human_authored_selection_does_not_make_bootstrap_eligible(tmp_path):
    candidate = ingest(tmp_path)["candidate"]
    packet = build_human_authored_candidate_review_packet(candidate)
    selection = record_human_candidate_selection(
        packet,
        selected_candidate_id=candidate["candidate_id"],
        selected_by="human-operator",
    )

    with pytest.raises(CandidatePromotionError, match="insufficient product context"):
        prepare_selected_candidate_bootstrap(packet, selection=selection)


def test_human_authored_candidate_builds_existing_product_decision_target(tmp_path):
    candidate = ingest(tmp_path)["candidate"]
    decision = register_candidate_selection_decision(
        candidate,
        decision_id="DEC-HUMAN-001",
        source_run="human-proposal-ingress-test",
        work_item_id="WORK-HUMAN-001",
        human_actor={"kind": "operator", "id": "human"},
        observed_at="2026-09-14T00:00:00Z",
        result="selected",
    )

    normalized = validate_decision(decision)
    assert normalized["decision_type"] == "new_product_candidate_selection"
    assert normalized["target"]["track"] == "new-product"
    assert normalized["target"]["candidate_id"] == candidate["candidate_id"]
    assert normalized["authorities"]["candidate_selected"] is True
    assert normalized["authorities"]["repository_creation_approved"] is False
    assert normalized["authorities"]["agent_ready_allowed"] is False
    assert normalized["authorities"]["implementation_write_approved"] is False


def test_non_new_product_review_packet_is_rejected_with_track_neutral_wording():
    fixture = json.loads(
        (ROOT / "schemas" / "examples" / "common-handoff.new-project.valid.json").read_text(encoding="utf-8")
    )

    with pytest.raises(CandidatePromotionError, match="canonical New Product review packet"):
        record_human_candidate_selection(fixture, selected_candidate_id="M-01", selected_by="operator")


def test_scan_root_json_ids_are_reserved(tmp_path):
    scan_root = tmp_path / "scan"
    scan_root.mkdir()
    (scan_root / "existing.json").write_text(
        json.dumps({"prototype_candidate_ids": ["IDEA-2026-005", "IDEA-2026-006"]}),
        encoding="utf-8",
    )

    result = ingest_human_authored_proposal(
        proposal_payload(),
        output_path=tmp_path / "candidate.json",
        registry_path=tmp_path / "registry.json",
        scan_root=scan_root,
    )

    assert result["candidate"]["candidate_id"] not in {"IDEA-2026-005", "IDEA-2026-006"}
    assert result["candidate"]["candidate_id"] == "IDEA-2026-001"


def test_cli_writes_only_local_candidate_artifacts(tmp_path, capsys):
    from scripts.human_proposal_ingress import main

    proposal_path = tmp_path / "proposal.json"
    proposal_path.write_text(json.dumps(proposal_payload()), encoding="utf-8")
    output_path = tmp_path / "out.json"
    registry_path = tmp_path / "registry.json"

    code = main(
        [
            "--proposal",
            str(proposal_path),
            "--output",
            str(output_path),
            "--registry",
            str(registry_path),
            "--scan-root",
            str(tmp_path / "empty"),
        ]
    )

    assert code == 0
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    captured = capsys.readouterr().out
    assert payload["candidate_id"] in captured
    assert registry["allocations"][0]["candidate_id"] == payload["candidate_id"]
    assert payload["source_type"] == "human-authored-product-proposal"
    assert '"replayed": false' in captured or '"replayed":false' in captured.replace(" ", "")


def test_same_output_rerun_is_idempotent_no_op(tmp_path):
    first = ingest(tmp_path)
    second = ingest(tmp_path)

    assert second["replayed"] is True
    assert second["candidate"]["candidate_id"] == first["candidate"]["candidate_id"]
    registry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))
    assert len(registry["allocations"]) == 1
    assert registry["allocations"][0]["candidate_id"] == first["candidate"]["candidate_id"]


def test_same_output_different_proposal_fails_closed(tmp_path):
    ingest(tmp_path)
    with pytest.raises(HumanProposalIngressError, match="refusing overwrite"):
        ingest(
            tmp_path,
            proposal_payload(title="Different Title", summary="Different summary text."),
        )


def test_artifact_cannot_map_to_multiple_candidate_ids(tmp_path):
    result = ingest(tmp_path)
    artifact_id = result["candidate"]["artifact_id"]
    registry_path = tmp_path / "registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registry["allocations"].append(
        {
            "allocated_at": "2026-09-14T00:00:01Z",
            "artifact_id": artifact_id,
            "candidate_id": "IDEA-2026-888",
            "source_document": "docs/other.md",
            "source_type": HUMAN_SOURCE_TYPE,
            "title": "Other",
        }
    )
    registry_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(HumanProposalIngressError, match="multiple candidate_id"):
        ingest(tmp_path)


def test_malformed_registry_fails_closed(tmp_path):
    registry_path = tmp_path / "registry.json"
    registry_path.write_text("{not-json", encoding="utf-8")
    with pytest.raises(HumanProposalIngressError, match="malformed"):
        ingest(tmp_path, registry=registry_path)


def test_malformed_registry_missing_fields_fails_closed(tmp_path):
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps({"schema_version": 1, "allocations": [{"candidate_id": "IDEA-2026-001"}]}),
        encoding="utf-8",
    )
    with pytest.raises(HumanProposalIngressError, match="malformed"):
        ingest(tmp_path, registry=registry_path)


def test_registry_claim_without_candidate_file_is_repaired(tmp_path):
    first = ingest(tmp_path)
    output_path = tmp_path / "candidate.json"
    assert output_path.exists()
    output_path.unlink()
    repaired = ingest(tmp_path)

    assert repaired["repaired"] is True
    assert repaired["candidate"]["candidate_id"] == first["candidate"]["candidate_id"]
    assert output_path.exists()
    registry = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))
    assert len(registry["allocations"]) == 1


def test_candidate_without_registry_row_is_repaired(tmp_path):
    first = ingest(tmp_path)
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps({"schema_version": 1, "allocations": []}, indent=2) + "\n", encoding="utf-8")
    repaired = ingest(tmp_path)

    assert repaired["repaired"] is True
    assert repaired["candidate"]["candidate_id"] == first["candidate"]["candidate_id"]
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    assert len(registry["allocations"]) == 1
    assert registry["allocations"][0]["candidate_id"] == first["candidate"]["candidate_id"]


def test_duplicate_source_document_different_artifact_fails_closed(tmp_path):
    ingest(tmp_path, output=tmp_path / "candidate-a.json")
    with pytest.raises(HumanProposalIngressError, match="source_document is already allocated"):
        ingest(tmp_path, output=tmp_path / "candidate-b.json")


def test_default_identity_reservation_includes_fixture_and_historical_ids():
    reserved = collect_existing_candidate_ids()
    for candidate_id in HISTORICAL_FIXTURE_IDS:
        assert candidate_id in reserved
    allocated = allocate_candidate_id(reserved, "2026-09-14T00:00:00Z")
    assert allocated not in HISTORICAL_FIXTURE_IDS
    assert allocated.startswith("IDEA-2026-")


def test_candidate_schema_rejects_authority_escalation():
    assert (
        validate_json_main(
            [
                "--schema",
                str(ROOT / "schemas" / "human-authored-new-product-candidate.schema.json"),
                "--document",
                str(
                    ROOT
                    / "schemas"
                    / "examples"
                    / "human-authored-new-product-candidate.invalid-authority-escalation.json"
                ),
            ]
        )
        == 1
    )
