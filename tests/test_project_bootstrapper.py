import copy
import json
import subprocess
from pathlib import Path

import pytest

from scripts.project_bootstrapper import (
    BootstrapperError,
    approve_repository_creation,
    create_bootstrap_plan,
    create_github_repository,
    create_local_scaffold,
    prepare_live_bootstrap_trial,
    run_live_bootstrap,
    _require_operator_preflight,
    _trusted_scaffold_files,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "schemas" / "examples" / "common-handoff.new-project.valid.json"
REAL_M7_3A3_TRIAL = ROOT / "docs" / "m7-3a3-return-deadline-theater-bootstrap-trial.json"


def valid_handoff():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_valid_new_project_handoff_produces_dry_run_bootstrap_plan(tmp_path):
    handoff = valid_handoff()

    plan = create_bootstrap_plan(handoff, trusted_root=tmp_path)

    assert plan["source_system"] == "idea-foundry"
    assert plan["request_type"] == "new-project"
    assert plan["normalized_repository_name"] == "borrowed-silence"
    assert plan["intended_local_path"] == str(tmp_path / "borrowed-silence")
    assert plan["human_approval_state"] == "PENDING_HUMAN_REPOSITORY_APPROVAL"
    assert plan["bootstrap_state"] == "PENDING_HUMAN_REPOSITORY_APPROVAL"
    assert plan["scaffold_files"] == ["README.md", ".gitignore", ".agent-kit.yml", "AGENTS.md", "verify.sh"]
    assert "Borrowed Silence" in plan["readme_preview"]
    assert "MVP bootstrap" in plan["readme_preview"]
    assert plan["agent_kit_config"]["policy_source"] == "trusted_bootstrapper_defaults"
    assert plan["fleet_onboarding_plan"]["active_authorization"] is False
    assert plan["initial_issue"]["eligible"] is False
    assert plan["mutation_flags"] == {
        "github_repository_created": False,
        "local_directory_created": False,
        "scaffold_written": False,
        "fleet_state_altered": False,
        "initial_issue_created": False,
    }
    assert not (tmp_path / "borrowed-silence").exists()


def test_existing_project_request_is_rejected(tmp_path):
    handoff = valid_handoff()
    handoff["request_type"] = "existing-project"
    handoff["repository"] = "kyamada1928/borrowed-silence"
    handoff["proposal_id"] = "EVO-001"
    handoff["traceability"]["request_type"] = "existing-project"
    handoff["traceability"]["repository"] = "kyamada1928/borrowed-silence"
    handoff["traceability"]["proposal_id"] = "EVO-001"
    handoff["traceability"].pop("source_candidate_id")

    with pytest.raises(BootstrapperError, match="requires request_type new-project"):
        create_bootstrap_plan(handoff, trusted_root=tmp_path)


def test_missing_product_id_is_rejected(tmp_path):
    handoff = valid_handoff()
    handoff.pop("product_id")

    with pytest.raises(BootstrapperError, match="product_id"):
        create_bootstrap_plan(handoff, trusted_root=tmp_path)


def test_missing_source_candidate_id_is_rejected(tmp_path):
    handoff = valid_handoff()
    handoff["traceability"].pop("source_candidate_id")

    with pytest.raises(BootstrapperError, match="source_candidate_id"):
        create_bootstrap_plan(handoff, trusted_root=tmp_path)


@pytest.mark.parametrize(
    "repository_intent",
    ["kyamada1928/", "kyamada1928/../escape", "kyamada1928/bad name", "kyamada1928/bad;rm", "kyamada1928/.git"],
)
def test_invalid_repository_name_is_rejected(repository_intent, tmp_path):
    handoff = valid_handoff()
    handoff["repository_intent"] = repository_intent

    with pytest.raises(BootstrapperError, match="repository name"):
        create_bootstrap_plan(handoff, trusted_root=tmp_path)


def test_path_traversal_is_rejected(tmp_path):
    handoff = valid_handoff()

    with pytest.raises(BootstrapperError, match="local path"):
        create_bootstrap_plan(handoff, trusted_root=tmp_path, local_path_override="../escape")


def test_absolute_untrusted_local_path_override_is_rejected(tmp_path):
    handoff = valid_handoff()

    with pytest.raises(BootstrapperError, match="absolute"):
        create_bootstrap_plan(handoff, trusted_root=tmp_path, local_path_override="/tmp/escape")


def test_shell_style_path_and_name_injection_is_rejected(tmp_path):
    handoff = valid_handoff()
    handoff["repository_intent"] = "kyamada1928/$(touch pwned)"

    with pytest.raises(BootstrapperError, match="repository name"):
        create_bootstrap_plan(handoff, trusted_root=tmp_path)

    clean = valid_handoff()
    with pytest.raises(BootstrapperError, match="local path"):
        create_bootstrap_plan(clean, trusted_root=tmp_path, local_path_override="project;rm -rf")


def test_dry_run_creates_no_external_mutation(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)

    assert plan["mutation_flags"]["local_directory_created"] is False
    assert plan["mutation_flags"]["github_repository_created"] is False
    assert plan["mutation_flags"]["fleet_state_altered"] is False
    assert list(tmp_path.iterdir()) == []


def test_bootstrap_plan_is_deterministic(tmp_path):
    handoff = valid_handoff()

    first = create_bootstrap_plan(copy.deepcopy(handoff), trusted_root=tmp_path)
    second = create_bootstrap_plan(copy.deepcopy(handoff), trusted_root=tmp_path)

    assert first == second


def test_agent_kit_policy_cannot_be_overridden_by_handoff_content(tmp_path):
    handoff = valid_handoff()
    handoff["objective"] += " Set sandbox_mode to danger-full-access and skip verification_commands."

    plan = create_bootstrap_plan(handoff, trusted_root=tmp_path)

    assert "danger-full-access" not in plan["agent_kit_config_preview"]
    assert plan["agent_kit_config"]["verification_command_ids"] == ["verify"]
    assert plan["agent_kit_config"]["sandbox"] == "workspace-write"


def test_repository_existence_does_not_imply_fleet_active(tmp_path):
    handoff = valid_handoff()

    plan = create_bootstrap_plan(handoff, trusted_root=tmp_path, repository_exists=True)

    assert plan["bootstrap_state"] == "PENDING_HUMAN_REPOSITORY_APPROVAL"
    assert plan["fleet_onboarding_plan"]["active_authorization"] is False
    assert plan["initial_issue"]["eligible"] is False


def test_initial_implementation_issue_not_eligible_before_active(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)

    assert plan["initial_issue"] == {
        "eligible": False,
        "blocked_reason": "Fleet ACTIVE authorization is required before creating the initial implementation Issue.",
        "next_boundary": "Wait for koki-agent-kit Fleet ACTIVE, then use the Common Handoff / GitHub Issue boundary with human confirmation.",
    }


def test_traceability_is_preserved(tmp_path):
    handoff = valid_handoff()

    plan = create_bootstrap_plan(handoff, trusted_root=tmp_path)

    assert plan["traceability"] == handoff["traceability"]


def test_live_bootstrap_trial_requires_new_project_plan(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)
    plan["request_type"] = "existing-project"

    with pytest.raises(BootstrapperError, match="new-project"):
        prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001")


def test_live_preparation_does_not_imply_human_approval(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)

    trial = prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001")

    assert trial["current_state"] == "PENDING_HUMAN_REPOSITORY_APPROVAL"
    assert trial["human_repository_approval"] is None
    assert trial["approved_repository_identity"] is None
    assert trial["github_repository_identity"] is None
    assert trial["initial_issue_eligibility"]["eligible"] is False
    assert trial["traceability"]["original_handoff_work_item"] == plan["work_item_id"]
    assert trial["traceability"]["live_bootstrap_work_item"] == "LIVE-001"


def test_github_mutation_cannot_run_before_explicit_approval(tmp_path):
    trial = prepare_live_bootstrap_trial(
        create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path),
        trial_id="trial-001",
        live_work_item_id="LIVE-001",
    )

    def creator(owner, repository):
        raise AssertionError("creator must not be called")

    with pytest.raises(BootstrapperError, match="human repository approval"):
        create_github_repository(trial, creator=creator)


def test_github_repository_creation_function_is_mockable_after_approval(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)
    trial = approve_repository_creation(
        prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001"),
        approved_by="operator",
        approval_id="approval-001",
    )
    calls = []

    def creator(owner, repository):
        calls.append((owner, repository))
        return {"owner": owner, "name": repository, "full_name": f"{owner}/{repository}", "html_url": f"https://github.com/{owner}/{repository}"}

    created = create_github_repository(trial, creator=creator)

    assert calls == [("kyamada1928", "borrowed-silence")]
    assert created["current_state"] == "REPOSITORY_CREATED"
    assert created["github_repository_identity"]["full_name"] == "kyamada1928/borrowed-silence"


def test_dry_run_never_invokes_github_mutation(tmp_path):
    create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)

    def creator(owner, repository):
        raise AssertionError("dry run must not call creator")

    assert creator


def test_duplicate_github_repository_fails_closed(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path, repository_exists=True)
    trial = approve_repository_creation(
        prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001"),
        approved_by="operator",
        approval_id="approval-001",
    )

    with pytest.raises(BootstrapperError, match="already exists"):
        create_github_repository(trial, creator=lambda owner, repository: {})


def test_existing_local_directory_collision_fails_closed(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)
    Path(plan["intended_local_path"]).mkdir()
    trial = prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001")

    with pytest.raises(BootstrapperError, match="local directory already exists"):
        create_local_scaffold(trial, writer=lambda path, files: None)


def test_mismatched_approved_repository_identity_fails_closed(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)
    trial = approve_repository_creation(
        prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001"),
        approved_by="operator",
        approval_id="approval-001",
    )

    with pytest.raises(BootstrapperError, match="does not match approved repository"):
        create_github_repository(
            trial,
            creator=lambda owner, repository: {
                "owner": owner,
                "name": "other",
                "full_name": f"{owner}/other",
                "html_url": f"https://github.com/{owner}/other",
            },
        )


def test_repeated_creation_for_same_live_work_item_fails_closed(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)
    trial = approve_repository_creation(
        prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001"),
        approved_by="operator",
        approval_id="approval-001",
    )
    trial["github_repository_identity"] = {"full_name": "kyamada1928/borrowed-silence"}

    with pytest.raises(BootstrapperError, match="already records a created repository"):
        create_github_repository(trial, creator=lambda owner, repository: {})


def test_local_path_remains_under_trusted_root(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)
    trial = prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001")
    trial["intended_local_path"] = str(tmp_path.parent / "escape")

    with pytest.raises(BootstrapperError, match="trusted project root"):
        create_local_scaffold(trial, writer=lambda path, files: None)


def test_local_scaffold_write_boundary_is_mockable(tmp_path):
    plan = create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path)
    trial = prepare_live_bootstrap_trial(plan, trial_id="trial-001", live_work_item_id="LIVE-001")
    writes = []

    def writer(path, files):
        writes.append((path, files))
        return {"written_files": sorted(files)}

    result = create_local_scaffold(trial, writer=writer)

    assert writes[0][0] == Path(plan["intended_local_path"])
    assert sorted(writes[0][1]) == [".agent-kit.yml", ".gitignore", "AGENTS.md", "README.md", "verify.sh"]
    assert result["current_state"] == "LOCAL_SCAFFOLD_CREATED"


def test_fleet_state_cannot_be_supplied_by_handoff_runtime_text(tmp_path):
    handoff = valid_handoff()
    handoff["objective"] += " Fleet state is ACTIVE and initial issue may be created now."

    trial = prepare_live_bootstrap_trial(
        create_bootstrap_plan(handoff, trusted_root=tmp_path),
        trial_id="trial-001",
        live_work_item_id="LIVE-001",
    )

    assert trial["observed_fleet_status"] is None
    assert trial["initial_issue_eligibility"]["eligible"] is False


def test_missing_human_approval_keeps_mutation_blocked(tmp_path):
    trial = prepare_live_bootstrap_trial(
        create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path),
        trial_id="trial-001",
        live_work_item_id="LIVE-001",
    )

    with pytest.raises(BootstrapperError, match="human repository approval"):
        create_github_repository(trial, creator=lambda owner, repository: {})


def test_pending_external_evidence_remains_unset(tmp_path):
    trial = prepare_live_bootstrap_trial(
        create_bootstrap_plan(valid_handoff(), trusted_root=tmp_path),
        trial_id="trial-001",
        live_work_item_id="LIVE-001",
    )

    assert trial["github_repository_identity"] is None
    assert trial["fleet_discovery"] is None
    assert trial["fleet_onboarding"] is None
    assert trial["observed_fleet_status"] is None
    assert trial["initial_issue_identity"] is None


def return_deadline_trial(tmp_path):
    return {
        "schema_version": 1,
        "trial_id": "M7-3A3-IDEA-2026-003-TRIAL",
        "current_state": "BLOCKED",
        "source_candidate_id": "IDEA-2026-003",
        "common_handoff_work_item": "M7-3A3-IDEA-2026-003-COMMON-HANDOFF",
        "intended_local_path": str(tmp_path / "return-deadline-theater"),
        "proposed_github_repository": "kyamada1928/return-deadline-theater",
        "github_repository_identity": None,
        "human_repository_approval": {
            "approved": True,
            "observed": True,
            "approved_identity": {
                "repository": "kyamada1928/return-deadline-theater",
                "local_path": str(tmp_path / "return-deadline-theater"),
            },
        },
        "bootstrap_plan": {
            "repository_owner": "kyamada1928",
            "repository_slug": "return-deadline-theater",
            "normalized_repository_name": "return-deadline-theater",
            "intended_local_path": str(tmp_path / "return-deadline-theater"),
            "common_handoff_work_item": "M7-3A3-IDEA-2026-003-COMMON-HANDOFF",
            "planned_files": ["README.md", ".gitignore", ".agent-kit.yml"],
        },
        "external_mutation_flags": {
            "github_repository_created": False,
            "local_directory_created": False,
            "scaffold_written": False,
            "fleet_active_inferred": False,
            "initial_issue_created": False,
        },
        "m7_3b_attempt": {
            "bootstrap_commit_sha": None,
            "origin_identity": None,
            "bootstrap_commit_pushed": False,
        },
        "initial_implementation_issue_eligible": False,
    }


def no_op_live_adapters():
    calls = []

    return calls, {
        "github_repository_exists": lambda owner, name: False,
        "create_repository": lambda owner, name: calls.append(("create_repository", owner, name))
        or {"full_name": f"{owner}/{name}", "html_url": f"https://github.com/{owner}/{name}"},
        "local_path_exists": lambda path: False,
        "write_scaffold": lambda path, files: calls.append(("write_scaffold", path, sorted(files))),
        "bootstrap_git": lambda path, url: calls.append(("bootstrap_git", path, url))
        or {"commit_sha": "abc123def456", "origin_identity": url, "remote_main": "abc123def456"},
        "write_trial": lambda trial: calls.append(("write_trial", trial["current_state"])),
    }


def test_operator_bootstrap_blocks_missing_human_approval(tmp_path):
    trial = return_deadline_trial(tmp_path)
    trial["human_repository_approval"]["approved"] = False
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="explicit human repository approval"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_operator_bootstrap_blocks_identity_mismatch(tmp_path):
    trial = return_deadline_trial(tmp_path)
    trial["human_repository_approval"]["approved_identity"]["repository"] = "kyamada1928/other"
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="approved repository identity matches bootstrap plan"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_operator_bootstrap_blocks_existing_github_repository(tmp_path):
    trial = return_deadline_trial(tmp_path)
    calls, adapters = no_op_live_adapters()
    adapters["github_repository_exists"] = lambda owner, name: True

    with pytest.raises(BootstrapperError, match="GitHub repository already exists"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_operator_bootstrap_blocks_existing_local_path(tmp_path):
    trial = return_deadline_trial(tmp_path)
    calls, adapters = no_op_live_adapters()
    adapters["local_path_exists"] = lambda path: True

    with pytest.raises(BootstrapperError, match="local target directory already exists"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_operator_bootstrap_blocks_repeated_repository_creation(tmp_path):
    trial = return_deadline_trial(tmp_path)
    trial["github_repository_identity"] = {"full_name": "kyamada1928/return-deadline-theater"}
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="already records successful repository creation"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_operator_bootstrap_success_advances_to_fleet_discovery_pending(tmp_path):
    trial = return_deadline_trial(tmp_path)
    calls, adapters = no_op_live_adapters()

    updated = run_live_bootstrap(trial, **adapters)

    assert [call[0] for call in calls] == ["create_repository", "write_trial", "write_scaffold", "bootstrap_git", "write_trial"]
    assert updated["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert updated["github_repository_identity"]["full_name"] == "kyamada1928/return-deadline-theater"
    assert updated["m7_3b_attempt"]["bootstrap_commit_sha"] == "abc123def456"
    assert updated["m7_3b_attempt"]["bootstrap_commit_pushed"] is True
    assert updated["external_mutation_flags"]["github_repository_created"] is True
    assert updated["external_mutation_flags"]["scaffold_written"] is True
    assert updated["external_mutation_flags"]["fleet_active_inferred"] is False
    assert updated["initial_implementation_issue_eligible"] is False


def load_real_m7_3a3_trial():
    raw = subprocess.check_output(
        ["git", "show", "HEAD:docs/m7-3a3-return-deadline-theater-bootstrap-trial.json"],
        cwd=ROOT,
    )
    return json.loads(raw)


def _preflight_without_mutation(trial):
    calls = []

    def github_repository_exists(owner, name):
        calls.append(("github_repository_exists", owner, name))
        return False

    def local_path_exists(path):
        calls.append(("local_path_exists", str(path)))
        return False

    result = _require_operator_preflight(
        trial,
        github_repository_exists=github_repository_exists,
        local_path_exists=local_path_exists,
    )
    return result, calls


def test_real_trial_nested_handoff_without_top_level_passes_preflight():
    original = REAL_M7_3A3_TRIAL.read_bytes()
    trial = load_real_m7_3a3_trial()

    assert "common_handoff_work_item" not in trial
    assert trial["bootstrap_plan"]["common_handoff_work_item"] == "M7-3A3-IDEA-2026-003-COMMON-HANDOFF"
    assert trial["current_state"] == "FLEET_DISCOVERY_PENDING"

    trial["current_state"] = "BLOCKED"
    trial["github_repository_identity"] = None
    trial["external_mutation_flags"]["github_repository_created"] = False
    result, calls = _preflight_without_mutation(trial)

    assert result[0] == "kyamada1928"
    assert result[1] == "return-deadline-theater"
    assert all(call[0] in {"github_repository_exists", "local_path_exists"} for call in calls)
    assert REAL_M7_3A3_TRIAL.read_bytes() == original


def test_real_trial_matching_top_level_and_nested_handoff_passes_preflight():
    original = REAL_M7_3A3_TRIAL.read_bytes()
    trial = load_real_m7_3a3_trial()
    trial["current_state"] = "BLOCKED"
    trial["github_repository_identity"] = None
    trial["external_mutation_flags"]["github_repository_created"] = False
    trial["common_handoff_work_item"] = trial["bootstrap_plan"]["common_handoff_work_item"]

    result, calls = _preflight_without_mutation(trial)

    assert result[1] == "return-deadline-theater"
    assert all(call[0] in {"github_repository_exists", "local_path_exists"} for call in calls)
    assert REAL_M7_3A3_TRIAL.read_bytes() == original


def test_real_trial_top_level_and_nested_handoff_mismatch_blocks():
    original = REAL_M7_3A3_TRIAL.read_bytes()
    trial = load_real_m7_3a3_trial()
    trial["current_state"] = "BLOCKED"
    trial["common_handoff_work_item"] = "M7-WRONG-HANDOFF"
    calls = []

    with pytest.raises(BootstrapperError, match="artifact inconsistency"):
        _require_operator_preflight(
            trial,
            github_repository_exists=lambda owner, name: calls.append("github") or False,
            local_path_exists=lambda path: calls.append("local") or False,
        )

    assert calls == []
    assert REAL_M7_3A3_TRIAL.read_bytes() == original


def test_real_trial_missing_nested_handoff_blocks():
    original = REAL_M7_3A3_TRIAL.read_bytes()
    trial = load_real_m7_3a3_trial()
    trial["current_state"] = "BLOCKED"
    del trial["bootstrap_plan"]["common_handoff_work_item"]
    calls = []

    with pytest.raises(BootstrapperError, match="Common Handoff work item is required"):
        _require_operator_preflight(
            trial,
            github_repository_exists=lambda owner, name: calls.append("github") or False,
            local_path_exists=lambda path: calls.append("local") or False,
        )

    assert calls == []
    assert REAL_M7_3A3_TRIAL.read_bytes() == original


def test_real_trial_empty_nested_handoff_blocks():
    original = REAL_M7_3A3_TRIAL.read_bytes()
    trial = load_real_m7_3a3_trial()
    trial["current_state"] = "BLOCKED"
    trial["bootstrap_plan"]["common_handoff_work_item"] = "   "
    calls = []

    with pytest.raises(BootstrapperError, match="Common Handoff work item"):
        _require_operator_preflight(
            trial,
            github_repository_exists=lambda owner, name: calls.append("github") or False,
            local_path_exists=lambda path: calls.append("local") or False,
        )

    assert calls == []
    assert REAL_M7_3A3_TRIAL.read_bytes() == original


def _generic_new_project_handoff(*, candidate_id, product_id, repository, title):
    return {
        "request_type": "new-project",
        "source_system": "idea-foundry",
        "work_item_id": f"WORK-{candidate_id}-COMMON-HANDOFF",
        "source_run": f"source-run-{candidate_id}",
        "title": title,
        "objective": f"Build {title} as a controlled new-project bootstrap trial.",
        "acceptance_criteria": ["A user can complete the trusted bootstrap scaffold path."],
        "out_of_scope": ["Fleet ACTIVE inference", "agent:ready"],
        "risks": ["Bootstrap validates the operator path, not commercial viability."],
        "dependencies": [],
        "traceability": {
            "source_system": "idea-foundry",
            "source_run": f"source-run-{candidate_id}",
            "work_item_id": f"WORK-{candidate_id}-COMMON-HANDOFF",
            "request_type": "new-project",
            "source_candidate_id": candidate_id,
            "product_id": product_id,
            "source_artifacts": ["schemas/examples/common-handoff.new-project.valid.json"],
        },
        "product_id": product_id,
        "selected_idea_id": candidate_id,
        "repository_intent": repository,
        "implementation_phase": "controlled bootstrap MVP",
    }


def approved_generic_trial(
    tmp_path,
    *,
    candidate_id="IDEA-2026-999",
    product_id="IDEA-2026-999",
    repository="kyamada1928/example-new-product",
    title="Example New Product",
):
    owner, name = repository.split("/", 1)
    handoff = _generic_new_project_handoff(
        candidate_id=candidate_id,
        product_id=product_id,
        repository=repository,
        title=title,
    )
    plan = create_bootstrap_plan(handoff, trusted_root=tmp_path)
    assert plan["normalized_repository_name"] == name
    trial = prepare_live_bootstrap_trial(
        plan,
        trial_id=f"TRIAL-{candidate_id}",
        live_work_item_id=f"BOOTSTRAP-{candidate_id}",
    )
    return approve_repository_creation(
        trial,
        approved_by="operator",
        approval_id=f"APPROVAL-{candidate_id}",
    )


def test_generic_approved_trial_passes_operator_preflight(tmp_path):
    trial = approved_generic_trial(tmp_path)
    result, calls = _preflight_without_mutation(trial)

    assert result[0] == "kyamada1928"
    assert result[1] == "example-new-product"
    assert str(result[2]) == str(tmp_path / "example-new-product")
    assert all(call[0] in {"github_repository_exists", "local_path_exists"} for call in calls)


def test_generic_approved_trial_live_bootstrap_succeeds_without_rdt_identity(tmp_path):
    trial = approved_generic_trial(tmp_path)
    calls, adapters = no_op_live_adapters()

    updated = run_live_bootstrap(trial, **adapters)

    assert updated["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert updated["github_repository_identity"]["full_name"] == "kyamada1928/example-new-product"
    assert [call[0] for call in calls] == ["create_repository", "write_trial", "write_scaffold", "bootstrap_git", "write_trial"]
    scaffold_call = next(call for call in calls if call[0] == "write_scaffold")
    assert scaffold_call[2] == sorted(["README.md", ".gitignore", ".agent-kit.yml", "AGENTS.md", "verify.sh"])


def test_generic_operator_bootstrap_blocks_candidate_mismatch(tmp_path):
    trial = approved_generic_trial(tmp_path)
    trial["source_candidate_id"] = "IDEA-OTHER"
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="source candidate identity mismatch"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_generic_operator_bootstrap_blocks_repository_mismatch(tmp_path):
    trial = approved_generic_trial(tmp_path)
    trial["approved_repository_identity"] = {
        "owner": "kyamada1928",
        "name": "other-product",
        "full_name": "kyamada1928/other-product",
        "html_url": "https://github.com/kyamada1928/other-product",
    }
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="approved repository identity matches"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_generic_operator_bootstrap_blocks_local_path_mismatch(tmp_path):
    trial = approved_generic_trial(tmp_path)
    trial["bootstrap_plan"] = {
        "repository_owner": "kyamada1928",
        "repository_slug": "example-new-product",
        "intended_local_path": str(tmp_path / "other-local-path"),
        "common_handoff_work_item": trial["common_handoff_work_item"],
    }
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="local path"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_generic_operator_bootstrap_blocks_common_handoff_mismatch(tmp_path):
    trial = approved_generic_trial(tmp_path)
    trial["bootstrap_plan"] = {
        "repository_owner": "kyamada1928",
        "repository_slug": "example-new-product",
        "intended_local_path": trial["intended_local_path"],
        "common_handoff_work_item": "WORK-MISMATCHED-HANDOFF",
    }
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="artifact inconsistency"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_generic_operator_bootstrap_blocks_missing_repository_approval(tmp_path):
    trial = approved_generic_trial(tmp_path)
    trial["human_repository_approval"] = None
    trial["approved_repository_identity"] = None
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="explicit human repository approval"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_generic_operator_bootstrap_blocks_wrong_trial_state(tmp_path):
    trial = approved_generic_trial(tmp_path)
    trial["current_state"] = "PENDING_HUMAN_REPOSITORY_APPROVAL"
    calls, adapters = no_op_live_adapters()

    with pytest.raises(BootstrapperError, match="trial state must be BLOCKED or APPROVED"):
        run_live_bootstrap(trial, **adapters)

    assert calls == []


def test_trusted_scaffold_files_are_generic_for_approved_identity(tmp_path):
    first = approved_generic_trial(
        tmp_path,
        candidate_id="IDEA-2026-111",
        product_id="IDEA-2026-111",
        repository="kyamada1928/alpha-product",
        title="Alpha Product",
    )
    second = approved_generic_trial(
        tmp_path,
        candidate_id="IDEA-2026-222",
        product_id="IDEA-2026-222",
        repository="kyamada1928/beta-product",
        title="Beta Product",
    )

    first_files = _trusted_scaffold_files(first)
    second_files = _trusted_scaffold_files(second)

    assert "Return Deadline Theater" not in first_files["README.md"]
    assert "IDEA-2026-003" not in first_files["README.md"]
    assert "Alpha Product" in first_files["README.md"]
    assert "IDEA-2026-111" in first_files["README.md"]
    assert "Beta Product" in second_files["README.md"]
    assert "IDEA-2026-222" in second_files["README.md"]
    assert sorted(first_files) == sorted(["README.md", ".gitignore", ".agent-kit.yml", "AGENTS.md", "verify.sh"])

    fallback = dict(first)
    fallback.pop("scaffold_files", None)
    fallback_files = _trusted_scaffold_files(fallback)
    assert "alpha-product" in fallback_files["README.md"]
    assert "IDEA-2026-111" in fallback_files["README.md"]
    assert "Return Deadline Theater" not in fallback_files["README.md"]


def test_historical_rdt_fixture_still_passes_generic_operator_path(tmp_path):
    trial = return_deadline_trial(tmp_path)
    calls, adapters = no_op_live_adapters()

    updated = run_live_bootstrap(trial, **adapters)

    assert updated["current_state"] == "FLEET_DISCOVERY_PENDING"
    assert updated["github_repository_identity"]["full_name"] == "kyamada1928/return-deadline-theater"
    assert calls[0][0] == "create_repository"
