import json
import re
import subprocess
from pathlib import Path

import pytest

from scripts.completion_feedback_bridge import (
    build_decision_context,
    resolve_completion_lineage,
    resolve_handoff_and_next_slice,
)
from scripts.m8_telegram_live_trial import require_m8_callback_decision_id
from scripts.runtime_state import is_runtime_state_name


ROOT = Path(__file__).resolve().parents[1]
HABIT_REPO = "kyamada1928/example-habit-tracker"
HABIT_ARTIFACTS = [
    "docs/existing-project-product-goal-habit-ops-v1.json",
    "docs/existing-project-habit-ops-v1-common-handoff.json",
    "docs/production-v1-run-v1-common-handoff.json",
    "docs/production-v1-run-v1-issue-draft.json",
    "docs/production-v1-run-v1-issue-preview.md",
]


def _tracked_docs():
    result = subprocess.run(["git", "ls-files", "docs"], cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip("not a git checkout")
    return set(result.stdout.split())


def test_every_imported_script_module_is_tracked():
    result = subprocess.run(["git", "ls-files", "scripts", "tests"], cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip("not a git checkout")
    tracked = set(result.stdout.split())
    imported = set()
    for path in sorted(tracked):
        if path.endswith(".py"):
            source = (ROOT / path).read_text(encoding="utf-8")
            imported.update(re.findall(r"^\s*(?:from|import)\s+scripts\.([A-Za-z0-9_]+)", source, flags=re.MULTILINE))
    missing = sorted(name for name in imported if f"scripts/{name}.py" not in tracked)
    assert not missing, f"tracked code imports untracked modules: {missing}"


def test_tracked_common_handoffs_reference_only_tracked_artifacts():
    tracked = _tracked_docs()
    handoffs = sorted(path for path in tracked if path.endswith(".json") and "common-handoff" in path)
    assert handoffs
    for path in handoffs:
        handoff = json.loads((ROOT / path).read_text(encoding="utf-8"))
        traceability = handoff.get("traceability") if isinstance(handoff.get("traceability"), dict) else {}
        for ref in traceability.get("source_artifacts") or []:
            if isinstance(ref, str) and ref.startswith("docs/"):
                assert ref in tracked, f"{path} references untracked {ref}"


def test_canonical_product_artifacts_are_tracked_and_not_runtime_state():
    tracked = _tracked_docs()
    for path in HABIT_ARTIFACTS:
        assert path in tracked
        assert not is_runtime_state_name(Path(path).name)


def test_issue_7_lineage_and_next_slice_resolve_from_tracked_content(tmp_path):
    tracked = _tracked_docs()
    state = tmp_path / "production-v1"
    state.mkdir()
    run = {
        "schema_version": 1,
        "run_id": "human-goal-IDEA-2026-002-habit-ops-v1",
        "run_type": "existing-project",
        "state": "COMPLETE",
        "product_id": "IDEA-2026-002",
        "proposal_id": "HABIT-OPS-V1",
        "work_item_id": "GOAL-IDEA-2026-002-HABIT-OPS-V1",
        "repository": HABIT_REPO,
        "artifact_refs": {
            "common_handoff": "docs/production-v1-run-v1-common-handoff.json",
            "issue_draft": "docs/production-v1-run-v1-issue-draft.json",
            "issue_preview": "docs/production-v1-run-v1-issue-preview.md",
        },
        "source_artifact_refs": [
            "docs/existing-project-product-goal-habit-ops-v1.json",
            "docs/existing-project-habit-ops-v1-common-handoff.json",
            "docs/production-v1-run-v1-common-handoff.json",
            "docs/production-v1-run-v1-issue-draft.json",
            "docs/production-v1-run-v1-issue-preview.md",
        ],
        "external_identities": {"repository": HABIT_REPO, "github_issue_number": 7, "pull_request_number": 8},
    }
    (state / "production-v1-run-habit-ops-v1-state.json").write_text(json.dumps(run), encoding="utf-8")
    assert all(ref in tracked for ref in run["source_artifact_refs"])

    lineage = resolve_completion_lineage(
        root=ROOT,
        state_dir=state,
        repository=HABIT_REPO,
        issue_number=7,
        pull_request_number=8,
        traceability={
            "product_id": "IDEA-2026-002",
            "work_item_id": "GOAL-IDEA-2026-002-HABIT-OPS-V1",
            "source_run": "human-goal-IDEA-2026-002-habit-ops-v1",
            "proposal_id": "HABIT-OPS-V1",
        },
    )
    assert lineage["handoff_ref"] == "docs/production-v1-run-v1-common-handoff.json"
    identity = {
        "product_id": "IDEA-2026-002",
        "repository": HABIT_REPO,
        "issue_number": 7,
        "pull_request_number": 8,
        "merge_sha": "a5aa27a7ea9bc5a8b1f19bfcd3c379c25c55be6d",
        "completion_key": "ck",
        "work_item_id": "GOAL-IDEA-2026-002-HABIT-OPS-V1",
        "issue_title": "HABIT Operations Loop V1 S1: Observe",
    }
    resolved = resolve_handoff_and_next_slice(
        root=ROOT,
        identity=identity,
        observation={"completed_acceptance_criteria": lineage["handoff"]["acceptance_criteria"]},
        repository=HABIT_REPO,
        lineage=lineage,
    )
    assert resolved["handoff_scope"] == "product_goal_slice"
    assert resolved["proposal"]["slice"]["slice_id"] == "HABIT-OPS-V1-S2"
    assert resolved["proposal"]["completed_slice"]["slice_id"] == "HABIT-OPS-V1-S1"
    context = build_decision_context(identity=identity, handoff=resolved["handoff"], proposal=resolved["proposal"], source_run="cfb-IDEA-2026-002-i7")
    assert require_m8_callback_decision_id(context["decision_id"]) == "DEC-CFB-IDEA-2026-002-7-HABIT-OPS-V1-S2"
