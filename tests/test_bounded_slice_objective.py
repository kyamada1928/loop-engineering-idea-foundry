import copy
import json
from pathlib import Path

from scripts.common_handoff import validate_common_handoff
from scripts.completion_feedback_bridge import generate_goal_slice_proposal
from scripts.production_v1_runner import advance_run, create_run
from scripts.production_v1_supervisor import _existing_project_common_handoff_from_run


REPO = "kyamada1928/loop-engineering-product"
VERBOSE_SUMMARY = (
    "Persist immutable Discord interaction evidence for Human Gates: interaction ID, actor user ID, "
    "guild ID, channel ID, message ID, decision ID, resolved callback, raw component/custom ID when "
    "available, received_at, gateway boot/session identity, append result, and consume result. Fix "
    "missing actor evidence on kit Write Approval and Merge Approval. Require two explicit confirmation "
    "steps from the same actor before Issue Ready, Write Approval, Merge Approval, or Publish Approval; "
    "the first click must not perform the canonical mutation; duplicate confirmation is exactly-once; "
    "expired confirmation must not mutate external state. Discord is the sole human-facing operational "
    "interface. Route all Development Loop human-facing messages to Discord: Product Decision, Issue Ready, "
    "Write Approval, Merge Approval, Recovery, blocked notifications, verification failure, implementation "
    "failure, completion, warnings requiring operator attention, lifecycle status intended for humans, and "
    "future HABIT Publish Approval. Retire Telegram from Development Loop human-facing communication for "
    "Human Decisions, blocked notifications, errors, recovery notices, completion notices, and operational "
    "warnings. Send zero human-facing Telegram messages. Do not fallback to Telegram when Discord is "
    "unavailable; fail closed and preserve pending Human Decision and operator notification state. "
    "Investigate whether Telegram is used outside the Development Loop; if no required non-Development-Loop "
    "dependency remains, M2 may disable or remove the Telegram channel connection from live OpenClaw "
    "configuration without exposing credentials; if another supported workflow still depends on Telegram, "
    "keep that connection, ensure Development Loop sends zero Telegram messages, and report the remaining "
    "unrelated dependency. Tests make no real Discord or Telegram sends. Issue Ready human-facing "
    "presentation must show the program title and slice title (for this program: Development Loop "
    "Self-Maintenance V1 / M1 — Bounded Identity & S6 Recovery, and the equivalent canonical names for "
    "later slices) instead of Program=unspecified or a raw slice dictionary string, without changing "
    "canonical underlying data. If kit actor evidence cannot be changed from loop-engineering-product, "
    "open a follow-on existing-project slice for that repository through this same loop."
)
STRUCTURED_ACS = [
    "Development Loop sends zero human-facing Telegram messages.",
    "Human Decision authority remains Discord.",
    "two-step confirmation is required before Issue Ready.",
]
RISKS = ["Scope creep into a later implementation slice", "Accidentally treating unverified dependencies as verified"]
OUT_OF_SCOPE = ["DLSM-V1-M3 Remaining Runtime State Cleanup", "HABIT Operations Loop V1 S6 Publish implementation"]


def _identity():
    return {
        "product_id": "DLSM-V1",
        "issue_number": 148,
        "pull_request_number": 150,
        "merge_sha": "33759b14e3a28182f6aff8df11fcc32791223719",
        "issue_title": "Development Loop Self-Maintenance V1: Bounded Identity and S6 Recovery",
        "repository": REPO,
        "work_item_id": "GOAL-DLSM-V1-M1",
        "completion_key": "test-completion-key",
    }


def _plan(*, summary=VERBOSE_SUMMARY, name="Discord Human Gate Evidence, Confirmation & Telegram Retirement", title="Development Loop Self-Maintenance V1"):
    return {
        "goal_ref": "docs/existing-project-product-goal-dlsm-v1.json",
        "goal": {
            "goal_id": "DLSM-V1",
            "title": title,
            "out_of_scope": list(OUT_OF_SCOPE),
        },
        "completed_slice": {"slice_id": "DLSM-V1-M1"},
        "next_slice": {
            "slice_id": "DLSM-V1-M2",
            "order": 2,
            "name": name,
            "summary": summary,
            "acceptance_criteria": list(STRUCTURED_ACS),
        },
        "later_slices": [{"slice_id": "DLSM-V1-M3", "name": "Remaining Runtime State Cleanup", "summary": "cleanup"}],
    }


def _waiting_run(proposal):
    run = advance_run(
        create_run(
            run_id="cfb-DLSM-V1-i148",
            run_type="existing-project",
            work_item_id="GOAL-DLSM-V1-M1-NEXT-DLSM-V1-M2",
            repository=REPO,
            product_id="DLSM-V1",
            proposal_id=proposal["proposal_id"],
        )
    )
    run["pending_decision_context"] = {
        "decision_id": "DEC-CFB-DLSM-V1-148-DLSM-V1-M2",
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "DLSM-V1", "name": "Development Loop Self-Maintenance V1"},
        "repository": {"full_name": REPO},
        "proposal": proposal,
        "target": {
            "track": "existing-product",
            "product_id": "DLSM-V1",
            "proposal_id": proposal["proposal_id"],
            "repository": REPO,
        },
    }
    return run


def test_short_objective_is_unchanged_on_handoff(tmp_path):
    proposal = generate_goal_slice_proposal(
        plan=_plan(summary="Record Discord interaction evidence for Human Gates."),
        identity=_identity(),
        observation={"completed_acceptance_criteria": ["M1 done"]},
    )
    assert len(proposal["objective"]) < 2000
    original = proposal["objective"]
    handoff = _existing_project_common_handoff_from_run(_waiting_run(proposal), root=tmp_path)
    assert handoff["objective"] == original
    validate_common_handoff(handoff)


def test_verbose_slice_metadata_yields_bounded_valid_objective(tmp_path):
    assert len(VERBOSE_SUMMARY) > 2000
    proposal = generate_goal_slice_proposal(plan=_plan(), identity=_identity(), observation={"completed_acceptance_criteria": ["M1 done"]})
    stuffed = (
        "Implement only implementation slice DLSM-V1-M2 "
        "(Discord Human Gate Evidence, Confirmation & Telegram Retirement) of "
        f"Development Loop Self-Maintenance V1: {VERBOSE_SUMMARY}"
    )
    assert proposal["objective"] != stuffed
    assert len(proposal["objective"]) <= 2000
    assert "DLSM-V1-M2" in proposal["objective"]
    assert "Telegram" in proposal["objective"] or "Telegram" in proposal["acceptance_criteria"][0]
    handoff = _existing_project_common_handoff_from_run(_waiting_run(proposal), root=tmp_path)
    assert len(handoff["objective"]) <= 2000
    validate_common_handoff(handoff)


def test_requirements_and_acceptance_criteria_are_not_lost():
    proposal = generate_goal_slice_proposal(plan=_plan(), identity=_identity(), observation={"completed_acceptance_criteria": ["M1 done"]})
    assert proposal["problem_opportunity"] == VERBOSE_SUMMARY
    assert VERBOSE_SUMMARY in proposal["acceptance_criteria"]
    assert "two explicit confirmation" in VERBOSE_SUMMARY
    assert "Retire Telegram" in VERBOSE_SUMMARY
    assert "interaction ID" in VERBOSE_SUMMARY


def test_risks_and_out_of_scope_are_unchanged(tmp_path):
    proposal = generate_goal_slice_proposal(plan=_plan(), identity=_identity(), observation={"completed_acceptance_criteria": ["M1 done"]})
    assert proposal["risks"] == RISKS
    assert "DLSM-V1-M3 Remaining Runtime State Cleanup" in proposal["out_of_scope"]
    assert "HABIT Operations Loop V1 S6 Publish implementation" in proposal["out_of_scope"]
    stored = copy.deepcopy(proposal)
    handoff = _existing_project_common_handoff_from_run(_waiting_run(proposal), root=tmp_path)
    assert proposal["risks"] == stored["risks"]
    assert proposal["out_of_scope"] == stored["out_of_scope"]
    assert proposal["acceptance_criteria"] == stored["acceptance_criteria"]
    for item in RISKS:
        assert item in handoff["risks"]
    for item in stored["out_of_scope"]:
        assert item in handoff["out_of_scope"]
    assert stored["acceptance_criteria"] == handoff["acceptance_criteria"]


def test_japanese_and_english_slice_text_is_preserved(tmp_path):
    summary = "証跡を残す。" + ("evidence " * 400) + "確認は二段階。Telegram は使わない。"
    name = "Discord人間ゲートの証跡と確認"
    proposal = generate_goal_slice_proposal(
        plan=_plan(summary=summary, name=name, title="開発ループ自己保守 V1"),
        identity=_identity(),
        observation={"completed_acceptance_criteria": ["完了"]},
    )
    assert name in proposal["objective"]
    assert "証跡を残す。" in proposal["problem_opportunity"]
    assert "確認は二段階。Telegram は使わない。" in proposal["acceptance_criteria"][0]
    assert len(proposal["objective"]) <= 2000
    handoff = _existing_project_common_handoff_from_run(_waiting_run(proposal), root=tmp_path)
    assert name in handoff["objective"]
    assert "証跡を残す。" in handoff["acceptance_criteria"][0]
    validate_common_handoff(handoff)


def test_bounded_objective_is_deterministic(tmp_path):
    first = generate_goal_slice_proposal(plan=_plan(), identity=_identity(), observation={"completed_acceptance_criteria": ["M1 done"]})
    second = generate_goal_slice_proposal(plan=_plan(), identity=_identity(), observation={"completed_acceptance_criteria": ["M1 done"]})
    assert first["objective"] == second["objective"]
    left = _existing_project_common_handoff_from_run(_waiting_run(copy.deepcopy(first)), root=tmp_path)
    right = _existing_project_common_handoff_from_run(_waiting_run(copy.deepcopy(second)), root=tmp_path)
    assert left["objective"] == right["objective"] == first["objective"]


def test_already_selected_verbose_proposal_projects_bounded_handoff_without_rewriting_authority(tmp_path):
    proposal = generate_goal_slice_proposal(plan=_plan(), identity=_identity(), observation={"completed_acceptance_criteria": ["M1 done"]})
    proposal["objective"] = (
        "Implement only implementation slice DLSM-V1-M2 "
        "(Discord Human Gate Evidence, Confirmation & Telegram Retirement) of "
        f"Development Loop Self-Maintenance V1: {VERBOSE_SUMMARY}"
    )
    assert len(proposal["objective"]) > 2000
    approved = proposal["objective"]
    run = _waiting_run(proposal)
    handoff = _existing_project_common_handoff_from_run(run, root=tmp_path)
    assert run["pending_decision_context"]["proposal"]["objective"] == approved
    assert len(handoff["objective"]) <= 2000
    assert "DLSM-V1-M2" in handoff["objective"]
    assert VERBOSE_SUMMARY in handoff["acceptance_criteria"]
    validate_common_handoff(handoff)


def test_live_dlsm_v1_m2_product_goal_summary_is_covered(tmp_path):
    goal = json.loads(Path("docs/existing-project-product-goal-dlsm-v1.json").read_text(encoding="utf-8"))
    slice_m2 = next(item for item in goal["implementation_slices"] if item["slice_id"] == "DLSM-V1-M2")
    proposal = generate_goal_slice_proposal(
        plan=_plan(summary=slice_m2["summary"], name=slice_m2["name"], title=goal["title"]),
        identity=_identity(),
        observation={"completed_acceptance_criteria": ["M1 done"]},
    )
    assert len(proposal["objective"]) <= 2000
    handoff = _existing_project_common_handoff_from_run(_waiting_run(proposal), root=tmp_path)
    validate_common_handoff(handoff)
    assert slice_m2["summary"] == proposal["problem_opportunity"]
    assert "two explicit confirmation" in " ".join(handoff["acceptance_criteria"])
    assert "Retire Telegram" in " ".join(handoff["acceptance_criteria"]) or "zero human-facing Telegram" in " ".join(
        handoff["acceptance_criteria"]
    )
