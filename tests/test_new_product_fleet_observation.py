import copy
import json

import pytest

from scripts.github_issue_adapter import draft_github_issue
from scripts.new_product_fleet_observation import observe_new_product_fleet
from scripts.production_v1_supervisor import SupervisorError, load_fleet_status_observation


REPOSITORY = "kyamada1928/example-new-product"
LOCAL_PATH = "/tmp/example-new-product"
OBSERVED_AT = "2026-09-23T00:00:00Z"


def _fleet_repository(identity=REPOSITORY, state="ACTIVE", local_path=LOCAL_PATH, repo_key="example-new-product"):
    owner, repo = identity.split("/", 1)
    return {
        "repoKey": repo_key,
        "owner": owner,
        "repo": repo,
        "identity": identity,
        "local": {"path": local_path, "realPath": local_path},
        "defaultBranch": "main",
        "state": state,
        "discoveredAt": "2026-09-23T00:00:00Z",
        "activatedAt": "2026-09-23T00:00:00Z" if state == "ACTIVE" else None,
        "lastHealthCheckAt": None,
        "reasonCode": None,
    }


def _write_registry(path, repositories):
    path.write_text(json.dumps({"schemaVersion": 1, "repositories": repositories}, indent=2) + "\n", encoding="utf-8")
    return path


def _handoff():
    return {
        "request_type": "new-project",
        "source_system": "idea-foundry",
        "work_item_id": "EXAMPLE-COMMON-HANDOFF",
        "source_run": "example-new-product",
        "title": "Example New Product",
        "objective": "Build the example product.",
        "acceptance_criteria": ["The full product loop can run after later human-scoped issues."],
        "out_of_scope": ["unrelated platform expansion"],
        "risks": ["scope can expand beyond the first foundation slice"],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [example]: external API availability"],
        "traceability": {
            "source_system": "idea-foundry",
            "source_run": "example-new-product",
            "work_item_id": "EXAMPLE-COMMON-HANDOFF",
            "request_type": "new-project",
            "source_candidate_id": "IDEA-EXAMPLE-001",
            "product_id": "IDEA-EXAMPLE-001",
            "source_artifacts": ["docs/example-product-definition.json"],
        },
        "product_id": "IDEA-EXAMPLE-001",
        "selected_idea_id": "IDEA-EXAMPLE-001",
        "repository_intent": REPOSITORY,
        "implementation_phase": "controlled bootstrap MVP",
    }


def _trial():
    identity = {
        "full_name": REPOSITORY,
        "html_url": "https://github.com/kyamada1928/example-new-product",
        "name": "example-new-product",
        "owner": "kyamada1928",
    }
    return {
        "schema_version": 1,
        "trial_id": "EXAMPLE-NEW-PRODUCT-TRIAL",
        "current_state": "FLEET_DISCOVERY_PENDING",
        "source_candidate_identity": "IDEA-EXAMPLE-001",
        "common_handoff_work_item": "EXAMPLE-COMMON-HANDOFF",
        "intended_local_path": LOCAL_PATH,
        "github_repository_identity": dict(identity),
        "approved_repository_identity": dict(identity),
        "planned_repository_identity": dict(identity),
        "local_repository_scaffold": "created",
        "external_mutation_flags": {
            "fleet_active_inferred": False,
            "github_repository_created": True,
            "initial_issue_created": False,
            "local_directory_created": True,
            "scaffold_written": True,
        },
        "safety": {
            "fleet_state_altered": False,
            "github_repository_created": False,
            "initial_issue_created": False,
            "local_directory_created": False,
            "scaffold_written": False,
        },
        "initial_issue_eligibility": {
            "eligible": False,
            "blocked_reason": "Fleet ACTIVE authorization is required before creating the initial implementation Issue.",
        },
        "initial_implementation_issue_eligible": False,
        "initial_issue_identity": None,
        "observed_fleet_status": None,
        "fleet_status": "not_observed / not_active",
        "fleet_discovery": "pending_supported_koki_agent_kit_discovery",
        "m7_3b_attempt": {
            "bootstrap_commit_sha": "abc123",
            "initial_issue_created": False,
            "result": "FLEET_DISCOVERY_PENDING",
        },
    }


def _observe(tmp_path, trial=None, handoff=None, repositories=None, registry_text=None, **kwargs):
    registry = tmp_path / "fleet-registry.json"
    if registry_text is None:
        _write_registry(registry, repositories if repositories is not None else [_fleet_repository()])
    else:
        registry.write_text(registry_text, encoding="utf-8")
    before = registry.read_text(encoding="utf-8")
    original = copy.deepcopy(trial if trial is not None else _trial())
    result = observe_new_product_fleet(
        original,
        _handoff() if handoff is None else handoff,
        registry_path=registry,
        observed_at=OBSERVED_AT,
        **kwargs,
    )
    return result, original, registry, before


def test_generic_active_observation_advances_to_initial_issue_ready(tmp_path):
    result, original, registry, before = _observe(tmp_path)

    assert result["advanced"] is True
    assert result["disposition"] == "INITIAL_ISSUE_READY"
    assert result["trial"]["current_state"] == "INITIAL_ISSUE_READY"
    assert result["trial"]["observed_fleet_status"] == "ACTIVE"
    observation = result["trial"]["fleet_observation"]
    assert observation["observed_repository"] == REPOSITORY
    assert observation["observed_local_path"] == LOCAL_PATH
    assert observation["observed_fleet_state"] == "ACTIVE"
    assert observation["observation_timestamp"] == OBSERVED_AT
    assert observation["observation_source"] == "koki-agent-kit fleet registry"
    assert original["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert registry.read_text(encoding="utf-8") == before


def test_repository_identity_mismatch_does_not_advance(tmp_path):
    repositories = [_fleet_repository(identity="kyamada1928/other-product", repo_key="other-product", local_path=LOCAL_PATH)]

    result, original, registry, before = _observe(tmp_path, repositories=repositories)

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "repository identity mismatch" in result["reason"]
    assert result["trial"]["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert result["issue_draft"] is None
    assert original["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert registry.read_text(encoding="utf-8") == before


def test_local_path_mismatch_does_not_advance(tmp_path):
    result, _, _, _ = _observe(tmp_path, repositories=[_fleet_repository(local_path="/tmp/somewhere-else")])

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "local path mismatch" in result["reason"]
    assert result["trial"]["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert result["issue_draft"] is None


def test_missing_fleet_entry_waits(tmp_path):
    result, _, _, _ = _observe(
        tmp_path,
        repositories=[_fleet_repository(identity="kyamada1928/other-product", repo_key="other-product", local_path="/tmp/other-product")],
    )

    assert result["advanced"] is False
    assert result["disposition"] == "WAIT"
    assert "Fleet repository not found" in result["reason"]
    assert result["issue_draft"] is None


def test_duplicate_fleet_entry_is_blocked(tmp_path):
    repositories = [
        _fleet_repository(repo_key="example-a"),
        _fleet_repository(repo_key="example-b"),
    ]

    result, _, _, _ = _observe(tmp_path, repositories=repositories)

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "ambiguous Fleet repository identity" in result["reason"]
    assert result["issue_draft"] is None


@pytest.mark.parametrize("state", ["DISCOVERED", "ONBOARDING", "DISABLED"])
def test_non_active_fleet_state_does_not_advance(tmp_path, state):
    result, _, _, _ = _observe(tmp_path, repositories=[_fleet_repository(state=state)])

    assert result["advanced"] is False
    assert result["disposition"] == "WAIT"
    assert result["trial"]["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert result["issue_draft"] is None


def test_blocked_fleet_state_does_not_advance(tmp_path):
    result, _, _, _ = _observe(tmp_path, repositories=[_fleet_repository(state="BLOCKED")])

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "BLOCKED" in result["reason"]
    assert result["trial"]["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert result["issue_draft"] is None


def test_malformed_registry_fails_closed(tmp_path):
    result, _, _, _ = _observe(tmp_path, registry_text="{")

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "Fleet registry" in result["reason"]
    assert result["issue_draft"] is None


def test_wrong_trial_state_does_not_advance_or_read_registry(tmp_path):
    trial = _trial()
    trial["current_state"] = "APPROVED"
    missing = tmp_path / "missing-fleet-registry.json"

    result = observe_new_product_fleet(trial, _handoff(), registry_path=missing, observed_at=OBSERVED_AT)

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "FLEET_DISCOVERY_PENDING" in result["reason"]
    assert result["trial"]["current_state"] == "APPROVED"
    assert result["issue_draft"] is None
    assert not missing.exists()


def test_missing_bootstrap_evidence_does_not_advance(tmp_path):
    trial = _trial()
    trial["local_repository_scaffold"] = None
    trial["external_mutation_flags"]["scaffold_written"] = False

    result, _, _, _ = _observe(tmp_path, trial=trial)

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "bootstrap completion evidence" in result["reason"]
    assert result["issue_draft"] is None


def test_missing_repository_identity_does_not_advance(tmp_path):
    trial = _trial()
    trial["github_repository_identity"] = None
    trial["approved_repository_identity"] = None
    trial["planned_repository_identity"] = None

    result, _, _, _ = _observe(tmp_path, trial=trial)

    assert result["advanced"] is False
    assert result["disposition"] == "BLOCKED"
    assert "repository identity" in result["reason"]
    assert result["issue_draft"] is None


def test_issue_draft_is_prepared_only_after_active_observation(tmp_path):
    calls = []

    def spy(handoff):
        calls.append(handoff)
        return draft_github_issue(handoff)

    waiting, _, _, _ = _observe(tmp_path, repositories=[_fleet_repository(state="DISCOVERED")], draft_issue=spy)
    assert waiting["issue_draft"] is None
    assert calls == []

    ready, _, _, _ = _observe(tmp_path, draft_issue=spy)
    assert ready["issue_draft"]["request_type"] == "new-project"
    assert ready["issue_draft"]["labels"] == []
    assert "github_issue" not in ready["issue_draft"]
    assert len(calls) == 1
    assert "UNVERIFIED_EXTERNAL_DEPENDENCY [example]: external API availability" in ready["issue_draft"]["body"]
    assert "smallest useful implementation foundation" in ready["issue_draft"]["body"]
    assert "The full product loop can run after later human-scoped issues." not in ready["issue_draft"]["body"]


def test_human_issue_gate_blocks_live_creation_and_agent_ready(tmp_path):
    result, _, _, _ = _observe(tmp_path)
    draft = result["issue_draft"]
    eligibility = result["trial"]["initial_issue_eligibility"]

    assert draft["labels"] == []
    assert "agent:ready" not in draft["labels"]
    assert eligibility["eligible"] is False
    assert eligibility["human_gate"] == "WAITING_HUMAN_ISSUE_APPROVAL"
    assert eligibility["draft_prepared"] is True
    assert result["trial"]["initial_issue_identity"] is None
    assert result["trial"]["external_mutation_flags"]["initial_issue_created"] is False
    assert result["trial"]["external_mutation_flags"]["fleet_active_inferred"] is False
    assert result["trial"]["safety"]["fleet_state_altered"] is False
    assert result["trial"]["safety"]["initial_issue_created"] is False
    assert result["trial"]["m7_3b_attempt"]["initial_issue_created"] is False


def test_policy_token_in_dependency_stays_unverified_and_source_text_is_preserved(tmp_path):
    handoff = _handoff()
    original = "UNVERIFIED_EXTERNAL_DEPENDENCY [example]: attribution model"
    handoff["dependencies"] = [original]

    result, _, _, _ = _observe(tmp_path, handoff=handoff)
    dependencies = result["issue_draft"]["body"].split("## Dependencies", 1)[1].split("## Traceability", 1)[0]

    assert "UNVERIFIED_EXTERNAL_DEPENDENCY [example]:" in dependencies
    assert original in dependencies
    assert "status: verified" not in dependencies.lower()
    assert result["trial"]["initial_issue_draft"]["source_dependencies"] == [original]


def test_existing_production_v1_fleet_observation_contract_is_unchanged(tmp_path):
    registry = _write_registry(tmp_path / "fleet-registry.json", [_fleet_repository()])
    before = registry.read_text(encoding="utf-8")

    assert load_fleet_status_observation(REPOSITORY, registry_path=registry) == {"fleet_status": "ACTIVE"}
    with pytest.raises(SupervisorError, match="Fleet repository not found"):
        load_fleet_status_observation("kyamada1928/missing-product", registry_path=registry)

    assert registry.read_text(encoding="utf-8") == before
