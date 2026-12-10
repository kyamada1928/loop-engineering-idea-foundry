import json
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "schemas"
EXAMPLES = SCHEMAS / "examples"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validator(schema_name):
    schema = load_json(SCHEMAS / schema_name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def assert_valid(schema_name, example_name):
    errors = list(validator(schema_name).iter_errors(load_json(EXAMPLES / example_name)))
    assert errors == []


def assert_invalid(schema_name, example_name):
    errors = list(validator(schema_name).iter_errors(load_json(EXAMPLES / example_name)))
    assert errors, f"{example_name} unexpectedly passed {schema_name}"


def test_idea_valid_sample_passes():
    assert_valid("idea.schema.json", "idea.valid.json")


def test_idea_missing_title_fails():
    assert_invalid("idea.schema.json", "idea.invalid-missing-title.json")


def test_idea_invalid_id_fails():
    assert_invalid("idea.schema.json", "idea.invalid-id.json")


def test_idea_empty_required_capabilities_fails():
    assert_invalid("idea.schema.json", "idea.invalid-empty-required-capabilities.json")


def test_idea_empty_risks_fails():
    assert_invalid("idea.schema.json", "idea.invalid-empty-risks.json")


def test_idea_additional_property_fails():
    assert_invalid("idea.schema.json", "idea.invalid-additional-property.json")


def test_evaluation_valid_sample_passes():
    assert_valid("evaluation.schema.json", "evaluation.valid.json")


def test_evaluation_invalid_decision_fails():
    assert_invalid("evaluation.schema.json", "evaluation.invalid-decision.json")


def test_evaluation_missing_reason_fails():
    assert_invalid("evaluation.schema.json", "evaluation.invalid-missing-reason.json")


def test_evaluation_score_below_range_fails():
    assert_invalid("evaluation.schema.json", "evaluation.invalid-score-low.json")


def test_evaluation_score_above_range_fails():
    assert_invalid("evaluation.schema.json", "evaluation.invalid-score-high.json")


def test_productized_idea_valid_sample_passes():
    assert_valid("productized-idea.schema.json", "productized-idea.valid.json")


def test_productized_idea_missing_out_of_scope_fails():
    assert_invalid("productized-idea.schema.json", "productized-idea.invalid-missing-out-of-scope.json")


def test_productized_idea_missing_kill_criteria_fails():
    assert_invalid("productized-idea.schema.json", "productized-idea.invalid-missing-kill-criteria.json")


def test_productized_idea_empty_mvp_scope_fails():
    assert_invalid("productized-idea.schema.json", "productized-idea.invalid-empty-mvp-scope.json")


def test_productized_idea_requires_technical_risks():
    assert_invalid("productized-idea.schema.json", "productized-idea.invalid-missing-technical-risks.json")


def test_productized_idea_requires_demand_risks():
    assert_invalid("productized-idea.schema.json", "productized-idea.invalid-missing-demand-risks.json")


def test_build_request_valid_sample_passes():
    assert_valid("build-request.schema.json", "build-request.valid.json")


def test_build_request_missing_target_repository_fails():
    assert_invalid("build-request.schema.json", "build-request.invalid-missing-repository.json")


def test_build_request_empty_acceptance_criteria_fails():
    assert_invalid("build-request.schema.json", "build-request.invalid-empty-acceptance-criteria.json")


def test_build_request_missing_verify_commands_fails():
    assert_invalid("build-request.schema.json", "build-request.invalid-missing-verify-command.json")


def test_build_request_missing_out_of_scope_fails():
    assert_invalid("build-request.schema.json", "build-request.invalid-missing-out-of-scope.json")


def test_existing_product_valid_sample_passes():
    assert_valid("existing-product.schema.json", "existing-product.valid.json")


def test_evolution_proposal_valid_sample_passes():
    assert_valid("evolution-proposal.schema.json", "evolution-proposal.valid.json")


def test_existing_product_handoff_valid_sample_passes():
    assert_valid("existing-product-handoff.schema.json", "existing-product-handoff.valid.json")


def test_existing_product_handoff_invalid_request_type_fails():
    assert_invalid("existing-product-handoff.schema.json", "existing-product-handoff.invalid-request-type.json")


def test_existing_product_handoff_missing_repository_fails():
    assert_invalid("existing-product-handoff.schema.json", "existing-product-handoff.invalid-missing-repository.json")


def test_existing_product_handoff_empty_acceptance_criteria_fails():
    assert_invalid(
        "existing-product-handoff.schema.json",
        "existing-product-handoff.invalid-empty-acceptance-criteria.json",
    )


def test_common_handoff_new_project_valid_sample_passes():
    assert_valid("common-handoff.schema.json", "common-handoff.new-project.valid.json")


def test_common_handoff_existing_project_valid_sample_passes():
    assert_valid("common-handoff.schema.json", "common-handoff.existing-project.valid.json")


def test_common_handoff_invalid_request_type_fails():
    assert_invalid("common-handoff.schema.json", "common-handoff.invalid-request-type.json")


def test_common_handoff_invalid_source_system_fails():
    assert_invalid("common-handoff.schema.json", "common-handoff.invalid-source-system.json")


def test_common_handoff_empty_acceptance_criteria_fails():
    assert_invalid("common-handoff.schema.json", "common-handoff.invalid-empty-acceptance-criteria.json")


def test_common_handoff_protected_override_fails():
    assert_invalid("common-handoff.schema.json", "common-handoff.invalid-protected-override.json")


def test_human_authored_product_proposal_valid_sample_passes():
    assert_valid("human-authored-product-proposal.schema.json", "human-authored-product-proposal.valid.json")


def test_human_authored_product_proposal_missing_title_fails():
    assert_invalid(
        "human-authored-product-proposal.schema.json",
        "human-authored-product-proposal.invalid-missing-title.json",
    )


def test_human_authored_new_product_candidate_valid_sample_passes():
    assert_valid(
        "human-authored-new-product-candidate.schema.json",
        "human-authored-new-product-candidate.valid.json",
    )


def test_human_authored_new_product_candidate_authority_escalation_fails():
    assert_invalid(
        "human-authored-new-product-candidate.schema.json",
        "human-authored-new-product-candidate.invalid-authority-escalation.json",
    )
