import json

from scripts.existing_project_product_goal import ensure_existing_project_proposal_objective
from scripts.production_v1_runner import advance_run, create_run
from scripts.runtime_state import resolve_artifact_ref
from scripts.production_v1_supervisor import (
    _existing_project_common_handoff_from_run,
    _prepare_issue_artifacts,
    supervise_once,
)


GOAL_OBJECTIVE = (
    "Build HABIT Operations Loop V1 for example-habit-tracker: "
    "Observe, Plan, Generate, Validate, Human Review, Publish, Measure, Learn, "
    "with Human-approved Publish and fail-closed external dependencies."
)


def _waiting_run():
    run = advance_run(
        create_run(
            run_id="human-goal-IDEA-2026-002-habit-ops-v1",
            run_type="existing-project",
            work_item_id="GOAL-IDEA-2026-002-HABIT-OPS-V1",
            repository="kyamada1928/example-habit-tracker",
            product_id="IDEA-2026-002",
            proposal_id="HABIT-OPS-V1",
        )
    )
    run["pending_decision_context"] = {
        "decision_id": "DEC-HABIT-OPS-V1-R2",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "IDEA-2026-002", "name": "Example Habit Tracker"},
        "repository": {"full_name": "kyamada1928/example-habit-tracker"},
        "proposal": {"proposal_id": "HABIT-OPS-V1", "title": "HABIT Operations Loop V1"},
        "target": {
            "track": "existing-product",
            "product_id": "IDEA-2026-002",
            "proposal_id": "HABIT-OPS-V1",
            "repository": "kyamada1928/example-habit-tracker",
        },
    }
    return run


def _write_goal(root, objective=GOAL_OBJECTIVE):
    docs = root / "docs"
    docs.mkdir(parents=True)
    (docs / "existing-project-product-goal-habit-ops-v1.json").write_text(
        json.dumps(
            {
                "artifact_kind": "existing-project-product-goal",
                "goal_id": "HABIT-OPS-V1",
                "objective": objective,
                "product": {"product_id": "IDEA-2026-002"},
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_explicit_existing_project_run_takes_objective_from_product_goal(tmp_path):
    _write_goal(tmp_path)
    run = ensure_existing_project_proposal_objective(_waiting_run(), root=tmp_path)

    assert run["pending_decision_context"]["proposal"]["objective"] == GOAL_OBJECTIVE
    assert "docs/existing-project-product-goal-habit-ops-v1.json" in run["source_artifact_refs"]


def test_existing_objective_is_not_replaced_by_a_product_goal(tmp_path):
    _write_goal(tmp_path, objective="A different goal objective.")
    run = _waiting_run()
    run["pending_decision_context"]["proposal"]["objective"] = "Design a migration and service change."

    ensured = ensure_existing_project_proposal_objective(run, root=tmp_path)

    assert ensured["pending_decision_context"]["proposal"]["objective"] == "Design a migration and service change."
    assert ensured["source_artifact_refs"] == []


def test_issue_handoff_uses_only_the_declared_slice(tmp_path):
    run = _waiting_run()
    proposal = run["pending_decision_context"]["proposal"]
    proposal["title"] = "HABIT Operations Loop V1 S1: Observe"
    proposal["objective"] = "Record one canonical candidate as DISCOVERED."
    proposal["acceptance_criteria"] = [
        "One new candidate receives exactly one canonical id and is stored as DISCOVERED.",
        "This issue creates no plan, draft, validation, publish approval, or publication.",
    ]
    proposal["out_of_scope"] = ["S2 Plan", "S6 Publish"]
    proposal["risks"] = ["This slice could be widened into a publish path."]
    proposal["dependencies"] = ["Completed AC1 and AC2 remain in place."]

    handoff = _existing_project_common_handoff_from_run(run, root=tmp_path)

    assert handoff["title"] == "HABIT Operations Loop V1 S1: Observe"
    assert handoff["objective"] == "Record one canonical candidate as DISCOVERED."
    assert handoff["acceptance_criteria"] == proposal["acceptance_criteria"]
    assert "S2 Plan" in handoff["out_of_scope"]
    assert "S6 Publish" in handoff["out_of_scope"]
    assert "Do not treat UNVERIFIED_EXTERNAL_DEPENDENCY entries as verified." in handoff["out_of_scope"]


def test_changed_slice_regenerates_existing_issue_artifacts(tmp_path):
    run = _waiting_run()
    proposal = run["pending_decision_context"]["proposal"]
    proposal["title"] = "HABIT Operations Loop V1"
    proposal["objective"] = "Build the whole operations loop."
    proposal["acceptance_criteria"] = ["Build the whole operations loop."]
    proposal["risks"] = ["The whole loop could be issued at once."]
    proposal["dependencies"] = ["Completed AC1 and AC2 remain in place."]
    prepared = _prepare_issue_artifacts(run, root=tmp_path)
    preview = resolve_artifact_ref(prepared["artifact_refs"]["issue_preview"], root=tmp_path)
    assert "Build the whole operations loop." in preview.read_text(encoding="utf-8")

    prepared["pending_decision_context"]["proposal"]["title"] = "HABIT Operations Loop V1 S1: Observe"
    prepared["pending_decision_context"]["proposal"]["objective"] = "Record one canonical candidate as DISCOVERED."
    prepared["pending_decision_context"]["proposal"]["acceptance_criteria"] = [
        "One new candidate receives exactly one canonical id and is stored as DISCOVERED."
    ]
    prepared["pending_decision_context"]["proposal"]["out_of_scope"] = ["S2 Plan"]
    regenerated = _prepare_issue_artifacts(prepared, root=tmp_path)
    body = preview.read_text(encoding="utf-8")

    assert regenerated["state"] == "WAITING_PRODUCT_DECISION"
    assert "HABIT Operations Loop V1 S1: Observe" in body
    assert "Record one canonical candidate as DISCOVERED." in body
    assert "S2 Plan" in body
    assert "Build the whole operations loop." not in body


def test_supervisor_consumes_selected_decision_after_objective_is_bound(tmp_path):
    _write_goal(tmp_path)
    handoff = {
        "request_type": "existing-project",
        "proposal_id": "HABIT-OPS-V1",
        "work_item_id": "GOAL-IDEA-2026-002-HABIT-OPS-V1",
        "objective": "Handoff objective that must not replace the Product Goal.",
        "risks": ["An unverified dependency could be treated as a live Publish path."],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: publishing API"],
    }
    (tmp_path / "docs" / "existing-project-habit-ops-v1-common-handoff.json").write_text(
        json.dumps(handoff) + "\n",
        encoding="utf-8",
    )
    run = _waiting_run()

    result = supervise_once(
        run,
        {
            "product_decisions": [
                {"decision_id": "DEC-HABIT-OPS-V1-R2", "result": "selected", "source_run": run["run_id"]}
            ],
            "fleet_status": "ACTIVE",
        },
        root=tmp_path,
    )

    assert result["run"]["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert result["run"]["human_decisions"]["product"] == "selected"
    assert result["run"]["pending_decision_context"]["proposal"]["objective"] == GOAL_OBJECTIVE
    handoff = json.loads(resolve_artifact_ref(result["run"]["artifact_refs"]["common_handoff"], root=tmp_path).read_text(encoding="utf-8"))
    assert handoff["objective"] == GOAL_OBJECTIVE
