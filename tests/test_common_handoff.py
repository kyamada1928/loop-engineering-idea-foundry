import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from scripts.common_handoff import (
    CommonHandoffValidationError,
    build_existing_project_common_handoff,
    build_new_project_common_handoff,
    validate_common_handoff,
)
from scripts.existing_product_evolution import FakeAgentAdapter, build_existing_product_handoff, run_existing_product_evolution


ROOT = Path(__file__).resolve().parents[1]


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_schema(payload):
    schema = load_json(ROOT / "schemas" / "common-handoff.schema.json")
    Draft202012Validator.check_schema(schema)
    errors = list(Draft202012Validator(schema).iter_errors(payload))
    assert errors == []


def build_request():
    return {
        "product_id": "IDEA-2026-001",
        "source_idea_id": "M-01",
        "source_run": "2026-07-28-borrowed-silence",
        "target_repository": "kyamada1928/borrowed-silence",
        "implementation_phase": "MVP bootstrap",
        "objective": "Build a tiny prototype that lets users create one time-boxed token.",
        "out_of_scope": ["payments", "public social network"],
        "acceptance_criteria": ["A user can create a token with recipient label and duration."],
        "technical_constraints": ["local-only prototype"],
        "protected_paths": ["src/secrets.py"],
        "verify_commands": ["pytest"],
        "source_documents": ["11_PRODUCTIZED_IDEAS.json", "12_FINAL_REPORT.json"],
    }


def product_payload():
    return {
        "product_id": "PROD-001",
        "product_name": "MapAlbum",
        "short_description": "A mobile app for turning walks into location-based photo albums.",
        "target_users": ["travelers", "parents documenting outings"],
        "current_capabilities": ["GPS photo grouping", "album timeline", "manual captions"],
        "known_limitations": ["album editing is slow", "sharing lacks context"],
        "user_feedback": ["I want an easier way to tell the story of a walk."],
        "constraints": ["keep data local first", "small-team MVP"],
    }


def test_valid_new_project_common_handoff():
    handoff = build_new_project_common_handoff(
        build_request(),
        work_item_id="WORK-060",
        selected_idea_id="M-01",
    )

    assert handoff["request_type"] == "new-project"
    assert handoff["source_system"] == "idea-foundry"
    assert handoff["product_id"] == "IDEA-2026-001"
    assert handoff["selected_idea_id"] == "M-01"
    assert handoff["repository_intent"] == "kyamada1928/borrowed-silence"
    assert handoff["traceability"]["source_candidate_id"] == "M-01"
    validate_schema(handoff)


def test_valid_existing_project_common_handoff(tmp_path):
    run = run_existing_product_evolution(tmp_path / "runs", "m5-existing", product_payload(), adapter=FakeAgentAdapter())
    m4_handoff = build_existing_product_handoff(
        run["run_path"],
        proposal_id="EVO-001",
        repository="kyamada1928/mapalbum",
        work_item_id="WORK-060",
        acceptance_criteria=["Album cleanup can be completed in a guided flow."],
        out_of_scope=["Automatic GitHub Issue creation"],
    )

    common = build_existing_project_common_handoff(m4_handoff["handoff_request"])

    assert common["request_type"] == "existing-project"
    assert common["repository"] == "kyamada1928/mapalbum"
    assert common["proposal_id"] == "EVO-001"
    assert common["traceability"]["repository"] == "kyamada1928/mapalbum"
    validate_schema(common)


def test_invalid_request_type_rejected():
    payload = build_new_project_common_handoff(build_request(), work_item_id="WORK-060", selected_idea_id="M-01")
    payload["request_type"] = "maintenance"

    with pytest.raises(CommonHandoffValidationError, match="common-handoff.schema.json validation failed"):
        validate_common_handoff(payload)


def test_source_system_other_than_idea_foundry_rejected():
    payload = build_new_project_common_handoff(build_request(), work_item_id="WORK-060", selected_idea_id="M-01")
    payload["source_system"] = "koki-agent-kit"

    with pytest.raises(CommonHandoffValidationError, match="source_system must be idea-foundry"):
        validate_common_handoff(payload)


def test_empty_acceptance_criteria_rejected():
    request = build_request()
    request["acceptance_criteria"] = []

    with pytest.raises(CommonHandoffValidationError, match="acceptance criteria are empty"):
        build_new_project_common_handoff(request, work_item_id="WORK-060", selected_idea_id="M-01")


def test_missing_source_run_rejected():
    request = build_request()
    request.pop("source_run")

    with pytest.raises(CommonHandoffValidationError, match="source_run is missing"):
        build_new_project_common_handoff(request, work_item_id="WORK-060", selected_idea_id="M-01")


def test_missing_work_item_id_rejected():
    with pytest.raises(CommonHandoffValidationError, match="work_item_id is missing"):
        build_new_project_common_handoff(build_request(), work_item_id="", selected_idea_id="M-01")


def test_existing_project_without_repository_rejected():
    payload = {
        "request_type": "existing-project",
        "source_system": "idea-foundry",
        "work_item_id": "WORK-060",
        "product_id": "PROD-001",
        "source_run": "m4-handoff",
        "proposal_id": "EVO-001",
        "title": "Improve MapAlbum",
        "objective": "Improve the flow.",
        "acceptance_criteria": ["The flow works."],
        "out_of_scope": ["GitHub Issue creation"],
        "risks": ["workflow may be narrow"],
        "dependencies": [],
        "traceability": {"source_system": "idea-foundry", "source_run": "m4-handoff", "work_item_id": "WORK-060", "request_type": "existing-project", "proposal_id": "EVO-001"},
    }

    with pytest.raises(CommonHandoffValidationError, match="common-handoff.schema.json validation failed"):
        validate_common_handoff(payload)


def test_existing_project_without_proposal_id_rejected():
    payload = build_existing_project_common_handoff(
        {
            "request_type": "existing-project",
            "source_system": "idea-foundry",
            "work_item_id": "WORK-060",
            "product_id": "PROD-001",
            "repository": "kyamada1928/mapalbum",
            "source_run": "m4-handoff",
            "proposal_id": "EVO-001",
            "title": "Improve MapAlbum",
            "objective": "Improve the flow.",
            "acceptance_criteria": ["The flow works."],
            "out_of_scope": ["GitHub Issue creation"],
            "risks": ["workflow may be narrow"],
            "dependencies": [],
            "traceability": {"source_system": "idea-foundry", "source_run": "m4-handoff", "proposal_id": "EVO-001"},
        }
    )
    payload.pop("proposal_id")

    with pytest.raises(CommonHandoffValidationError, match="common-handoff.schema.json validation failed"):
        validate_common_handoff(payload)


def test_new_project_without_source_candidate_id_rejected():
    with pytest.raises(CommonHandoffValidationError, match="source candidate id is missing"):
        build_new_project_common_handoff(build_request(), work_item_id="WORK-060", selected_idea_id="")


def test_protected_implementation_policy_override_rejected():
    payload = build_new_project_common_handoff(build_request(), work_item_id="WORK-060", selected_idea_id="M-01")
    payload["sandbox_mode"] = "danger-full-access"

    with pytest.raises(CommonHandoffValidationError, match="protected implementation policy override"):
        validate_common_handoff(payload)


def test_traceability_preserved_through_new_product_conversion():
    common = build_new_project_common_handoff(build_request(), work_item_id="WORK-060", selected_idea_id="M-01")

    assert common["traceability"] == {
        "source_system": "idea-foundry",
        "source_run": "2026-07-28-borrowed-silence",
        "work_item_id": "WORK-060",
        "request_type": "new-project",
        "source_candidate_id": "M-01",
        "product_id": "IDEA-2026-001",
        "source_artifacts": ["11_PRODUCTIZED_IDEAS.json", "12_FINAL_REPORT.json"],
    }


def test_traceability_preserved_through_existing_product_conversion(tmp_path):
    run = run_existing_product_evolution(tmp_path / "runs", "m5-trace", product_payload(), adapter=FakeAgentAdapter())
    m4_handoff = build_existing_product_handoff(
        run["run_path"],
        proposal_id="EVO-001",
        repository="kyamada1928/mapalbum",
        work_item_id="WORK-060",
        acceptance_criteria=["Album cleanup can be completed in a guided flow."],
        out_of_scope=["Automatic GitHub Issue creation"],
    )

    common = build_existing_project_common_handoff(m4_handoff["handoff_request"])

    assert common["traceability"]["source_system"] == "idea-foundry"
    assert common["traceability"]["source_run"] == "m5-trace"
    assert common["traceability"]["work_item_id"] == "WORK-060"
    assert common["traceability"]["request_type"] == "existing-project"
    assert common["traceability"]["proposal_id"] == "EVO-001"
    assert common["traceability"]["repository"] == "kyamada1928/mapalbum"


def test_adapter_output_is_deterministic():
    source = build_request()

    first = build_new_project_common_handoff(copy.deepcopy(source), work_item_id="WORK-060", selected_idea_id="M-01")
    second = build_new_project_common_handoff(copy.deepcopy(source), work_item_id="WORK-060", selected_idea_id="M-01")

    assert first == second
