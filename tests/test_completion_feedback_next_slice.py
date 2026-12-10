import json
from pathlib import Path

import pytest

from scripts.completion_feedback_bridge import (
    LINEAGE_HANDOFF_MISSING,
    NEXT_SLICE_SOURCE_AMBIGUOUS,
    LineageError,
    build_decision_context,
    resolve_completion_lineage,
    resolve_handoff_and_next_slice,
    run_completion_feedback_bridge,
)
from scripts.discord_presentation import present_discord_decision
from scripts.m8_telegram_live_trial import build_m8_button_presentation, require_m8_callback_decision_id


REPO = "kyamada1928/ExampleProduct"
PRODUCT = "IDEA-TEST-001"
GOAL_ID = "OPS-V1"
GOAL_RUN = "human-goal-IDEA-TEST-001-ops-v1"
GOAL_WORK_ITEM = "GOAL-IDEA-TEST-001-OPS-V1"
GOAL_REF = "docs/existing-project-product-goal-ops-v1.json"
GOAL_HANDOFF_REF = "docs/existing-project-ops-v1-common-handoff.json"
S1_HANDOFF_REF = "docs/production-v1-run-v1-common-handoff.json"
S1_ACS = ["every observed candidate receives exactly one canonical id", "retry does not create unintended duplicates"]
GOAL_ACS = [
    "One safe operational cycle can complete from an observed candidate through a plan and a draft.",
    "Validation evidence is bound to the candidate version.",
]


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _slices(*names):
    return [
        {"slice_id": f"{GOAL_ID}-S{index}", "order": index, "name": name, "summary": f"{name} summary for the candidate version."}
        for index, name in enumerate(names, start=1)
    ]


def _product_goal(slices=None, *, issue_scope="OPS-V1-S1", goal_id=GOAL_ID):
    return {
        "schema_version": 1,
        "artifact_kind": "existing-project-product-goal",
        "goal_id": goal_id,
        "title": "Ops Loop V1",
        "product": {"product_id": PRODUCT, "repository": REPO},
        "implementation_slices": _slices("Observe", "Plan", "Generate") if slices is None else slices,
        "issue_scope": {"slice_id": issue_scope} if issue_scope else {},
        "external_dependencies": [{"status": "UNVERIFIED_EXTERNAL_DEPENDENCY", "item": "publishing API"}],
        "out_of_scope": ["unrestricted autonomous publishing"],
    }


def _handoff(acs, *, title):
    return {
        "request_type": "existing-project",
        "product_id": PRODUCT,
        "proposal_id": GOAL_ID,
        "work_item_id": GOAL_WORK_ITEM,
        "source_run": GOAL_RUN,
        "repository": REPO,
        "title": title,
        "acceptance_criteria": acs,
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: publishing API"],
        "traceability": {"source_run": GOAL_RUN, "work_item_id": GOAL_WORK_ITEM, "proposal_id": GOAL_ID},
    }


def _run(state, name, *, run_id, issue, pr, handoff_ref, sources, proposal_id=GOAL_ID, work_item=GOAL_WORK_ITEM, lineage=None):
    run = {
        "schema_version": 1,
        "run_id": run_id,
        "run_type": "existing-project",
        "state": "COMPLETE",
        "work_item_id": work_item,
        "repository": REPO,
        "product_id": PRODUCT,
        "proposal_id": proposal_id,
        "artifact_refs": {"common_handoff": handoff_ref},
        "source_artifact_refs": sources,
        "external_identities": {"repository": REPO, "github_issue_number": issue, "pull_request_number": pr},
    }
    if lineage is not None:
        run["lineage"] = lineage
    _write_json(state / name, run)


@pytest.fixture
def layout(tmp_path):
    root = tmp_path / "root"
    docs = root / "docs"
    state = tmp_path / "state" / "production-v1"
    docs.mkdir(parents=True)
    state.mkdir(parents=True)
    _write_json(docs / "m9-normalized-outcomes.json", [])
    _write_json(docs / "m9-portfolio-knowledge.json", {"schema_version": 1, "outcome_ids": [], "products": {}, "provenance": []})
    return root, docs, state


def _goal_run(root, state, *, goal=None, s1_acs=S1_ACS, extra_sources=()):
    if goal is not False:
        _write_json(root / GOAL_REF, goal or _product_goal())
    _write_json(root / GOAL_HANDOFF_REF, _handoff(GOAL_ACS, title="Ops Loop V1"))
    _write_json(root / S1_HANDOFF_REF, _handoff(s1_acs, title="Ops Loop V1 S1: Observe"))
    sources = ([] if goal is False else [GOAL_REF]) + [GOAL_HANDOFF_REF, S1_HANDOFF_REF, *extra_sources]
    _run(state, "production-v1-run-ops-v1-state.json", run_id=GOAL_RUN, issue=7, pr=8, handoff_ref=S1_HANDOFF_REF, sources=sources)


def _identity(issue=7, pr=8, work_item=GOAL_WORK_ITEM):
    return {
        "product_id": PRODUCT,
        "repository": REPO,
        "issue_number": issue,
        "pull_request_number": pr,
        "merge_sha": "e" * 40,
        "completion_key": "ck",
        "work_item_id": work_item,
        "issue_title": "Ops Loop V1 S1: Observe",
    }


def _resolve(root, state, *, issue=7, completed=S1_ACS, work_item=GOAL_WORK_ITEM):
    lineage = resolve_completion_lineage(
        root=root, state_dir=state, repository=REPO, issue_number=issue, traceability={"product_id": PRODUCT, "work_item_id": work_item}
    )
    return resolve_handoff_and_next_slice(
        root=root,
        identity=_identity(issue=issue, work_item=work_item),
        observation={"completed_acceptance_criteria": list(completed)},
        repository=REPO,
        lineage=lineage,
    )


def _observation(issue=7, pr=8, completed=S1_ACS):
    return {
        "repository": REPO,
        "issue": {"number": issue, "title": "Ops Loop V1 S1: Observe", "state": "OPEN", "labels": ["agent:done"], "body": ""},
        "agent_labels": ["agent:done"],
        "write_claim": {"state": "merged", "runId": "w", "pullRequestNumber": pr, "verificationResult": "PASS"},
        "pull_request": {"number": pr, "state": "MERGED", "merge_sha": "e" * 40, "merged_at": "2026-10-02T00:00:00Z"},
        "traceability": {"product_id": PRODUCT, "work_item_id": GOAL_WORK_ITEM, "source_run": GOAL_RUN, "proposal_id": GOAL_ID},
        "completed_acceptance_criteria": list(completed),
        "observed_at": "2026-10-02T00:00:00Z",
    }


def test_completed_first_slice_previews_the_next_ordered_slice(layout):
    root, _docs, state = layout
    _goal_run(root, state)
    resolved = _resolve(root, state)
    proposal = resolved["proposal"]
    assert resolved["handoff_scope"] == "product_goal_slice"
    assert str(Path(resolved["handoff_path"]).relative_to(root)) == GOAL_HANDOFF_REF
    assert proposal["slice"] == {"slice_id": "OPS-V1-S2", "order": 2, "name": "Plan", "goal_id": GOAL_ID, "product_goal_ref": GOAL_REF}
    assert proposal["acceptance_criteria"][0] == "Plan summary for the candidate version."
    assert proposal["out_of_scope"][0] == "OPS-V1-S3 Generate"
    assert proposal["completed_slice"]["slice_id"] == "OPS-V1-S1"
    assert resolved["completion_semantics"]["next_slice_id"] == "OPS-V1-S2"
    context = build_decision_context(identity=_identity(), handoff=resolved["handoff"], proposal=proposal, source_run="cfb-IDEA-TEST-001-i7")
    assert context["decision_id"] == "DEC-CFB-IDEA-TEST-001-7-OPS-V1-S2"
    assert context["work_item_id"] == f"{GOAL_WORK_ITEM}-NEXT-OPS-V1-S2"
    require_m8_callback_decision_id(context["decision_id"])


def test_exhausted_slice_never_repeats_it_and_unfinished_slice_is_not_skipped(layout):
    root, _docs, state = layout
    _goal_run(root, state)
    assert _resolve(root, state)["proposal"]["slice"]["slice_id"] != "OPS-V1-S1"
    partial = _resolve(root, state, completed=S1_ACS[:1])
    assert partial["handoff_scope"] == "work_item"
    assert partial["proposal"]["acceptance_criteria"][0] == S1_ACS[1]


@pytest.mark.parametrize(
    "goal",
    [
        _product_goal(_slices("Observe", "Plan") + [{"slice_id": "OPS-V1-S9", "order": 2, "name": "Dup", "summary": "x"}]),
        _product_goal(_slices("Observe", "Plan") + [{"slice_id": "OPS-V1-S2", "order": 3, "name": "Dup", "summary": "x"}]),
        _product_goal([{"slice_id": "OPS-V1-S1", "name": "Observe", "summary": "x"}]),
        _product_goal(issue_scope=None),
        _product_goal(issue_scope="OPS-V1-S7"),
        _product_goal(_slices("Observe", "Plan") + [{"slice_id": "OPS-V1-S2b", "order": 2.5, "name": "x", "summary": "x"}]),
    ],
    ids=["duplicate-order", "duplicate-slice-id", "missing-order", "no-issue-scope", "unknown-completed-slice", "non-integer-order"],
)
def test_ambiguous_next_slice_source_fails_closed(layout, goal):
    root, _docs, state = layout
    _goal_run(root, state, goal=goal)
    with pytest.raises(LineageError) as exc:
        _resolve(root, state)
    assert exc.value.code == NEXT_SLICE_SOURCE_AMBIGUOUS


def test_two_product_goals_in_lineage_are_ambiguous(layout):
    root, _docs, state = layout
    _write_json(root / "docs/existing-project-product-goal-other.json", _product_goal())
    _goal_run(root, state, extra_sources=["docs/existing-project-product-goal-other.json"])
    with pytest.raises(LineageError) as exc:
        _resolve(root, state)
    assert exc.value.code == NEXT_SLICE_SOURCE_AMBIGUOUS


def test_slice_without_summary_is_ambiguous(layout):
    root, _docs, state = layout
    slices = _slices("Observe", "Plan")
    slices[1]["summary"] = "  "
    _goal_run(root, state, goal=_product_goal(slices))
    with pytest.raises(LineageError) as exc:
        _resolve(root, state)
    assert exc.value.code == NEXT_SLICE_SOURCE_AMBIGUOUS


def test_missing_product_goal_artifact_fails_closed_instead_of_falling_back(layout):
    root, _docs, state = layout
    _goal_run(root, state)
    (root / GOAL_REF).unlink()
    with pytest.raises(LineageError) as exc:
        _resolve(root, state)
    assert exc.value.code == LINEAGE_HANDOFF_MISSING


def test_missing_slice_handoff_keeps_existing_fail_closed_behavior(layout):
    root, _docs, state = layout
    _goal_run(root, state)
    (root / S1_HANDOFF_REF).unlink()
    with pytest.raises(LineageError) as exc:
        _resolve(root, state)
    assert exc.value.code == LINEAGE_HANDOFF_MISSING


def test_issue_7_equivalent_preview_has_no_live_trial_error(layout, monkeypatch):
    root, docs, state = layout
    _goal_run(root, state)
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: _observation())
    docs_before = sorted(p.name for p in docs.rglob("*"))
    state_before = sorted(p.name for p in state.iterdir())
    result = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=True)
    assert result["result"] == "dry-run"
    assert result["decision"]["decision_id"] == "DEC-CFB-IDEA-TEST-001-7-OPS-V1-S2"
    assert result["next_slice"]["slice"]["slice_id"] == "OPS-V1-S2"
    assert result["telegram"]["status"] == "dry_run_not_sent"
    assert sorted(p.name for p in docs.rglob("*")) == docs_before
    assert sorted(p.name for p in state.iterdir()) == state_before


def test_plain_sentence_goal_handoff_without_product_goal_still_previews(layout, monkeypatch):
    root, _docs, state = layout
    _goal_run(root, state, goal=False)
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: _observation())
    result = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=True)
    assert result["result"] == "dry-run"
    assert result["next_slice"]["acceptance_criteria"][0] == GOAL_ACS[0]
    assert result["next_slice"]["source_criterion"]["source"] == "derived"
    require_m8_callback_decision_id(result["decision"]["decision_id"])


def test_next_completion_continues_from_the_recorded_slice(layout, monkeypatch):
    root, docs, state = layout
    _goal_run(root, state)
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: _observation())
    prepared = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=False, send_telegram=False)
    assert prepared["result"] == "prepared"
    run = json.loads(Path(prepared["production_v1_run"]["path"]).read_text(encoding="utf-8"))
    assert run["lineage"]["slice"]["slice_id"] == "OPS-V1-S2"

    s2_ref = "docs/production-v1-run-i7-common-handoff.json"
    s2_acs = ["Plan summary for the candidate version."]
    _write_json(root / s2_ref, dict(_handoff(s2_acs, title="Ops Loop V1: Plan"), work_item_id=run["work_item_id"], source_run=run["run_id"], proposal_id=run["proposal_id"]))
    _run(
        state,
        "production-v1-run-s2-bound-state.json",
        run_id=run["run_id"],
        issue=9,
        pr=10,
        handoff_ref=s2_ref,
        sources=[*run["source_artifact_refs"], s2_ref],
        proposal_id=run["proposal_id"],
        work_item=run["work_item_id"],
        lineage=run["lineage"],
    )
    Path(prepared["production_v1_run"]["path"]).unlink()
    resolved = _resolve(root, state, issue=9, completed=s2_acs, work_item=run["work_item_id"])
    assert resolved["proposal"]["slice"]["slice_id"] == "OPS-V1-S3"
    assert resolved["proposal"]["completed_slice"]["slice_id"] == "OPS-V1-S2"


def test_last_slice_completion_is_terminal(layout):
    root, _docs, state = layout
    _goal_run(root, state, goal=_product_goal(_slices("Observe")))
    resolved = _resolve(root, state)
    assert resolved["proposal"] is None
    assert resolved["semantic"] == "dependency_blocked"
    assert resolved["completion_semantics"]["completed_slice_id"] == "OPS-V1-S1"


def test_slice_decision_card_is_japanese(layout):
    root, _docs, state = layout
    _goal_run(root, state)
    resolved = _resolve(root, state)
    context = build_decision_context(identity=_identity(), handoff=resolved["handoff"], proposal=resolved["proposal"], source_run="cfb-IDEA-TEST-001-i7")
    text, presentation, locale = present_discord_decision(
        "\n".join(context["approval_summary"]), build_m8_button_presentation(context), context=context
    )
    assert locale == "ja-JP"
    assert text.split("\n")[0] == "🔄 次の改善候補の確認"
    assert "次のスライス案:" in text
    assert "Ops Loop V1: Plan (OPS-V1-S2)" in text
    assert [button["label"] for block in presentation["blocks"] for button in block["buttons"]][0] == "✅ 次へ進む"
