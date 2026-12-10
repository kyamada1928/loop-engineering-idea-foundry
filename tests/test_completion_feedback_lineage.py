import functools
import json
from pathlib import Path

import pytest

from scripts.completion_feedback_bridge import (
    LEGACY_LINEAGE_AMBIGUOUS,
    LINEAGE_AMBIGUOUS,
    LINEAGE_CONFLICT,
    LINEAGE_FROM_RUN,
    LINEAGE_HANDOFF_MISSING,
    LINEAGE_LEGACY_PROPOSAL,
    LINEAGE_LEGACY_WORK_ITEM,
    LineageError,
    handoff_identity,
    parse_issue_traceability,
    resolve_completion_lineage,
    resolve_handoff_and_next_slice,
    run_completion_feedback_bridge,
)
from scripts.completion_feedback_hold import (
    HOLD_FILENAME,
    completion_feedback_hold,
    main as hold_main,
    release_completion_feedback_hold,
    set_completion_feedback_hold,
)
from scripts.production_v1_offpath_recovery import AUTO_RECOVERABLE, recover_once
from scripts.runtime_state import is_runtime_state_name


REPO = "kyamada1928/ExampleProduct"
PRODUCT = "IDEA-TEST-001"
GOAL_WORK_ITEM = "GOAL-IDEA-TEST-001-OPS-V1"
GOAL_RUN = "human-goal-IDEA-TEST-001-ops-v1"
FOUNDATION_WORK_ITEM = "HUMAN-PROPOSAL-IDEA-TEST-001-COMMON-HANDOFF"


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def layout(tmp_path):
    root = tmp_path / "root"
    docs = root / "docs"
    state = tmp_path / "state" / "production-v1"
    docs.mkdir(parents=True)
    state.mkdir(parents=True)
    _write_json(docs / "m9-normalized-outcomes.json", [])
    _write_json(
        docs / "m9-portfolio-knowledge.json",
        {"schema_version": 1, "outcome_ids": [], "products": {}, "provenance": []},
    )
    return root, docs, state


def _handoff(docs, name, *, work_item, source_run, proposal=None, title="Example Ops", acs=None, repository=REPO, product=PRODUCT):
    payload = {
        "product_id": product,
        "work_item_id": work_item,
        "source_run": source_run,
        "repository": repository,
        "title": title,
        "acceptance_criteria": acs or ["AC1 Observe: fixtures only", "AC2 Plan: fixtures only"],
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
        "traceability": {"source_run": source_run, "work_item_id": work_item},
    }
    if proposal:
        payload["proposal_id"] = proposal
        payload["traceability"]["proposal_id"] = proposal
    _write_json(docs / name, payload)
    return f"docs/{name}"


def _run(state, name, *, run_id, work_item, issue, handoff_ref, sources=(), pr=None, proposal="OPS-V1", repository=REPO, state_name="COMPLETE"):
    _write_json(
        state / name,
        {
            "schema_version": 1,
            "run_id": run_id,
            "run_type": "existing-project",
            "state": state_name,
            "work_item_id": work_item,
            "repository": repository,
            "product_id": PRODUCT,
            "proposal_id": proposal,
            "artifact_refs": {"common_handoff": handoff_ref},
            "source_artifact_refs": list(sources),
            "external_identities": {
                "repository": repository,
                "github_issue_number": issue,
                "github_issue_url": f"https://github.com/{repository}/issues/{issue}",
                "pull_request_number": pr,
            },
            "human_decisions": {"product": "selected"},
            "transitions": [],
        },
    )


def _observation(*, issue, pr, work_item, source_run, proposal=None, completed=None, title="Example Ops slice"):
    trace = {"product_id": PRODUCT, "work_item_id": work_item, "source_run": source_run, "proposal_id": proposal}
    return {
        "repository": REPO,
        "issue": {"number": issue, "title": title, "state": "OPEN", "labels": ["agent:done"], "body": ""},
        "agent_labels": ["agent:done"],
        "write_claim": {"state": "merged", "runId": "w-1", "pullRequestNumber": pr, "verificationResult": "PASS"},
        "pull_request": {"number": pr, "state": "MERGED", "merge_sha": "c" * 40, "merged_at": "2026-10-01T00:00:00Z"},
        "traceability": trace,
        "completed_acceptance_criteria": completed or ["AC1 Observe: fixtures only"],
        "observed_at": "2026-10-01T00:00:00Z",
    }


def _habit_like(docs, state, *, slice_acs=None, product_goal=None):
    """Goal handoff + S1 slice handoff sharing every canonical id, bound by one run to Issue #7."""
    goal_refs = []
    if product_goal is not None:
        _write_json(docs / "existing-project-product-goal-ops-v1.json", product_goal)
        goal_refs = ["docs/existing-project-product-goal-ops-v1.json"]
    goal = _handoff(
        docs,
        "existing-project-ops-v1-common-handoff.json",
        work_item=GOAL_WORK_ITEM,
        source_run=GOAL_RUN,
        proposal="OPS-V1",
        title="Ops Loop V1",
        acs=["AC1 Observe: fixtures only", "AC2 Plan: fixtures only", "AC3 Generate: fixtures only"],
    )
    slice_ref = _handoff(
        docs,
        "production-v1-run-v1-common-handoff.json",
        work_item=GOAL_WORK_ITEM,
        source_run=GOAL_RUN,
        proposal="OPS-V1",
        title="Ops Loop V1 S1: Observe",
        acs=slice_acs or ["AC1 Observe: fixtures only", "Observe retry is idempotent"],
    )
    _run(
        state,
        "production-v1-run-ops-v1-state.json",
        run_id=GOAL_RUN,
        work_item=GOAL_WORK_ITEM,
        issue=7,
        pr=8,
        handoff_ref=slice_ref,
        sources=[*goal_refs, goal, slice_ref, "docs/production-v1-run-v1-issue-preview.md"],
    )
    return goal, slice_ref


def _trace(work_item, source_run=None, proposal=None):
    return {"product_id": PRODUCT, "work_item_id": work_item, "source_run": source_run, "proposal_id": proposal}


def test_parse_issue_traceability_reads_proposal_id():
    body = "## Traceability\n- product_id: P\n- proposal_id: OPS-V1\n- work_item_id: W\n- source_run: R\n"
    assert parse_issue_traceability(body) == {"product_id": "P", "work_item_id": "W", "source_run": "R", "proposal_id": "OPS-V1"}


def test_handoff_identity_is_stable_and_ignores_titles():
    handoff = {"product_id": PRODUCT, "proposal_id": "OPS-V1", "work_item_id": GOAL_WORK_ITEM, "source_run": GOAL_RUN, "title": "A"}
    renamed = dict(handoff, title="Completely different title")
    assert handoff_identity(handoff, "docs/a-common-handoff.json") == handoff_identity(renamed, "docs/a-common-handoff.json")
    assert handoff_identity(handoff, "docs/a-common-handoff.json").startswith("HO-")
    assert handoff_identity(handoff, "docs/a-common-handoff.json") != handoff_identity(handoff, "docs/b-common-handoff.json")
    assert handoff_identity(dict(handoff, handoff_id="HO-explicit"), "docs/a-common-handoff.json") == "HO-explicit"


def test_normal_run_lineage_carries_canonical_ids(layout):
    root, docs, state = layout
    ref = _handoff(docs, "production-v1-run-n1-common-handoff.json", work_item="WI-NORMAL", source_run="run-normal")
    _run(state, "production-v1-run-n1-state.json", run_id="run-normal", work_item="WI-NORMAL", issue=9, pr=10, handoff_ref=ref)
    lineage = resolve_completion_lineage(
        root=root, state_dir=state, repository=REPO, issue_number=9, pull_request_number=10, traceability=_trace("WI-NORMAL", "run-normal")
    )
    assert lineage["lineage_source"] == LINEAGE_FROM_RUN
    assert (lineage["run_id"], lineage["work_item_id"], lineage["product_id"], lineage["proposal_id"]) == (
        "run-normal",
        "WI-NORMAL",
        PRODUCT,
        "OPS-V1",
    )
    assert (lineage["repository"], lineage["github_issue_number"], lineage["github_pr_number"]) == (REPO, 9, 10)
    assert lineage["handoff_ref"] == ref
    assert lineage["handoff_id"].startswith("HO-")
    assert lineage["issue_scope"]["acceptance_criteria_count"] == 2


def test_existing_project_goal_and_slice_handoffs_resolve_through_run(layout):
    root, docs, state = layout
    goal, slice_ref = _habit_like(docs, state)
    with pytest.raises(LineageError) as legacy:
        resolve_completion_lineage(root=root, state_dir=None, repository=REPO, issue_number=7, traceability=_trace(GOAL_WORK_ITEM, GOAL_RUN))
    assert legacy.value.code == LEGACY_LINEAGE_AMBIGUOUS

    lineage = resolve_completion_lineage(
        root=root, state_dir=state, repository=REPO, issue_number=7, pull_request_number=8, traceability=_trace(GOAL_WORK_ITEM, GOAL_RUN, "OPS-V1")
    )
    assert lineage["handoff_ref"] == slice_ref
    assert lineage["parent_handoff_refs"] == [goal]


def test_issue_7_equivalent_completion_feedback_resolves_without_ambiguity(layout, monkeypatch):
    root, docs, state = layout
    _goal, slice_ref = _habit_like(docs, state)
    observation = _observation(issue=7, pr=8, work_item=GOAL_WORK_ITEM, source_run=GOAL_RUN, proposal="OPS-V1")
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    result = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=True)
    assert result["result"] == "dry-run"
    assert result["identity"]["lineage"]["run_id"] == GOAL_RUN
    assert result["identity"]["lineage"]["handoff_ref"] == slice_ref
    assert result["next_slice"]["source_ac_id"] != "AC1 Observe"


def test_exhausted_slice_falls_back_to_the_runs_parent_handoff_only(layout):
    root, docs, state = layout
    goal, _slice = _habit_like(docs, state, slice_acs=["AC1 Observe: fixtures only"])
    _handoff(docs, "unrelated-foundation-common-handoff.json", work_item=FOUNDATION_WORK_ITEM, source_run="human-proposal-x")
    lineage = resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=7, traceability=_trace(GOAL_WORK_ITEM))
    identity = {"product_id": PRODUCT, "repository": REPO, "issue_number": 7, "pull_request_number": 8, "merge_sha": "c" * 40, "work_item_id": GOAL_WORK_ITEM}
    resolved = resolve_handoff_and_next_slice(
        root=root,
        identity=identity,
        observation={"completed_acceptance_criteria": ["AC1 Observe: fixtures only"]},
        repository=REPO,
        lineage=lineage,
    )
    assert resolved["handoff_scope"] == "product_foundation"
    assert str(Path(resolved["handoff_path"]).relative_to(root)) == goal
    assert resolved["proposal"]["source_ac_id"] == "AC2 Plan"


def test_multiple_slices_resolve_to_their_own_run(layout):
    root, docs, state = layout
    s1 = _handoff(docs, "production-v1-run-s1-common-handoff.json", work_item=GOAL_WORK_ITEM, source_run=GOAL_RUN, acs=["S1 only"])
    s2 = _handoff(docs, "production-v1-run-s2-common-handoff.json", work_item=GOAL_WORK_ITEM, source_run="cfb-run-s2", acs=["S2 only"])
    _run(state, "production-v1-run-s1-state.json", run_id=GOAL_RUN, work_item=GOAL_WORK_ITEM, issue=7, pr=8, handoff_ref=s1)
    _run(state, "production-v1-run-s2-state.json", run_id="cfb-run-s2", work_item=GOAL_WORK_ITEM, issue=9, pr=10, handoff_ref=s2)
    first = resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=7, traceability=_trace(GOAL_WORK_ITEM, GOAL_RUN))
    second = resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=9, traceability=_trace(GOAL_WORK_ITEM, "cfb-run-s2"))
    assert (first["run_id"], first["handoff_ref"]) == (GOAL_RUN, s1)
    assert (second["run_id"], second["handoff_ref"]) == ("cfb-run-s2", s2)
    assert first["handoff_id"] != second["handoff_id"]
    assert first["issue_scope"] != second["issue_scope"]


def test_same_title_issues_are_never_bound_by_title(layout):
    root, docs, state = layout
    a = _handoff(docs, "a-common-handoff.json", work_item="WI-A", source_run="run-a", title="Same Title")
    _handoff(docs, "b-common-handoff.json", work_item="WI-B", source_run="run-b", title="Same Title")
    lineage = resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=11, traceability=_trace("WI-A"))
    assert lineage["handoff_ref"] == a
    with pytest.raises(LineageError) as exc:
        resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=12, traceability={"product_id": PRODUCT})
    assert exc.value.code == LEGACY_LINEAGE_AMBIGUOUS


def test_legacy_lineage_uses_explicit_work_item_then_proposal(layout):
    root, docs, state = layout
    foundation = _handoff(docs, "human-authored-example-common-handoff.json", work_item=FOUNDATION_WORK_ITEM, source_run="human-proposal-x")
    proposed = _handoff(docs, "proposal-common-handoff.json", work_item="WI-OTHER", source_run="run-p", proposal="NEXT-P-1")
    by_work_item = resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=1, traceability=_trace(FOUNDATION_WORK_ITEM))
    assert (by_work_item["lineage_source"], by_work_item["handoff_ref"], by_work_item["run_id"]) == (LINEAGE_LEGACY_WORK_ITEM, foundation, None)
    by_proposal = resolve_completion_lineage(
        root=root, state_dir=state, repository=REPO, issue_number=3, traceability=_trace("WI-UNKNOWN", proposal="NEXT-P-1")
    )
    assert (by_proposal["lineage_source"], by_proposal["handoff_ref"]) == (LINEAGE_LEGACY_PROPOSAL, proposed)


def test_ambiguous_legacy_fails_closed_without_side_effects(layout, monkeypatch):
    root, docs, state = layout
    _handoff(docs, "one-common-handoff.json", work_item="WI-DUP", source_run="run-1")
    _handoff(docs, "two-common-handoff.json", work_item="WI-DUP", source_run="run-2")
    observation = _observation(issue=13, pr=14, work_item="WI-DUP", source_run="run-1")
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    before_docs = sorted(p.name for p in docs.iterdir())
    with pytest.raises(LineageError) as exc:
        run_completion_feedback_bridge(repository=REPO, issue_number=13, root=root, state_dir=state, dry_run=False, send_telegram=False)
    assert exc.value.code == LEGACY_LINEAGE_AMBIGUOUS
    assert sorted(p.name for p in docs.iterdir()) == before_docs
    assert list(state.iterdir()) == []


def test_bridge_cli_reports_lineage_block_as_evidence(layout, monkeypatch, capsys):
    from scripts.completion_feedback_bridge import main as bridge_main

    root, docs, state = layout
    observation = _observation(issue=5, pr=6, work_item="WI-LOST", source_run="cfb-lost")
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    code = bridge_main(["--repository", REPO, "--issue", "5", "--root", str(root), "--state-dir", str(state), "--dry-run"])
    out = json.loads(capsys.readouterr().out)
    assert code == 2
    assert (out["result"], out["reason_code"], out["issue_number"]) == ("BLOCKED", LEGACY_LINEAGE_AMBIGUOUS, 5)


def test_run_lineage_conflicts_fail_closed(layout):
    root, docs, state = layout
    ref = _handoff(docs, "production-v1-run-c1-common-handoff.json", work_item="WI-C", source_run="run-c")
    _run(state, "production-v1-run-c1-state.json", run_id="run-c", work_item="WI-C", issue=9, pr=10, handoff_ref=ref)
    with pytest.raises(LineageError) as work_item:
        resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=9, traceability=_trace("WI-OTHER"))
    assert work_item.value.code == LINEAGE_CONFLICT
    with pytest.raises(LineageError) as pr:
        resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=9, pull_request_number=99, traceability=_trace("WI-C"))
    assert pr.value.code == LINEAGE_CONFLICT


def test_two_runs_bound_to_one_issue_are_ambiguous(layout):
    root, docs, state = layout
    ref = _handoff(docs, "x-common-handoff.json", work_item="WI-X", source_run="run-x")
    _run(state, "production-v1-run-x1-state.json", run_id="run-x", work_item="WI-X", issue=9, handoff_ref=ref)
    _run(state, "production-v1-run-x2-state.json", run_id="run-x2", work_item="WI-X", issue=9, handoff_ref=ref)
    with pytest.raises(LineageError) as exc:
        resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=9, traceability=_trace("WI-X"))
    assert exc.value.code == LINEAGE_AMBIGUOUS


def test_run_with_missing_handoff_does_not_fall_back_to_globbing(layout):
    root, docs, state = layout
    _handoff(docs, "lookalike-common-handoff.json", work_item="WI-LOST", source_run="run-lost")
    _run(state, "production-v1-run-l1-state.json", run_id="run-lost", work_item="WI-LOST", issue=9, handoff_ref="docs/production-v1-run-l1-common-handoff.json")
    with pytest.raises(LineageError) as exc:
        resolve_completion_lineage(root=root, state_dir=state, repository=REPO, issue_number=9, traceability=_trace("WI-LOST"))
    assert exc.value.code == LINEAGE_HANDOFF_MISSING


def test_legacy_foundation_fallback_is_strict(layout):
    root, docs, state = layout
    _handoff(docs, "human-authored-example-common-handoff.json", work_item=FOUNDATION_WORK_ITEM, source_run="human-proposal-x", acs=["A", "B", "C"])
    _handoff(docs, "other-foundation-common-handoff.json", work_item="HUMAN-PROPOSAL-OTHER", source_run="human-proposal-y", acs=["A"])
    _handoff(docs, "slice-common-handoff.json", work_item=f"{FOUNDATION_WORK_ITEM}-NEXT-AC1", source_run="cfb-x", acs=["AC1 Observe: fixtures only"])
    identity = {"product_id": PRODUCT, "repository": REPO, "issue_number": 3, "pull_request_number": 4, "merge_sha": "c" * 40, "work_item_id": f"{FOUNDATION_WORK_ITEM}-NEXT-AC1"}
    with pytest.raises(LineageError) as exc:
        resolve_handoff_and_next_slice(
            root=root,
            identity=identity,
            observation={"completed_acceptance_criteria": ["AC1 Observe: fixtures only"]},
            repository=REPO,
        )
    assert exc.value.code == LEGACY_LINEAGE_AMBIGUOUS


def _cfb_condition(issue, pr):
    return {
        "conditions": [
            {
                "code": "completion_feedback_missing",
                "classification": AUTO_RECOVERABLE,
                "detail": {"repository": REPO, "issue_number": issue, "pull_request_number": pr},
            }
        ],
        "identity": {"count": 1, "candidates": [], "unique": {"repository": REPO}},
        "unconsumed_completions": [],
        "merge_invalidations": [],
        "human_wait": None,
        "observed_at": "2026-10-01T00:00:00Z",
    }


def _no_send(_context):
    raise AssertionError("Completion Feedback must not send a decision card")


def test_issue_5_equivalent_records_blocked_evidence_once_and_creates_nothing(layout, monkeypatch):
    root, docs, state = layout
    _handoff(docs, "human-authored-example-common-handoff.json", work_item=FOUNDATION_WORK_ITEM, source_run="human-proposal-x")
    _handoff(docs, "production-v1-run-i1-common-handoff.json", work_item=f"{FOUNDATION_WORK_ITEM}-NEXT-AC1-Discovery", source_run="cfb-IDEA-TEST-001-i1")
    lost_work_item = f"{FOUNDATION_WORK_ITEM}-NEXT-AC1-Discovery-NEXT-AC2-Eligibility"
    observation = _observation(issue=5, pr=6, work_item=lost_work_item, source_run="cfb-IDEA-TEST-001-i3", proposal="NEXT-IDEA-TEST-001-AC2 Eligibility-3")
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    cfb = functools.partial(run_completion_feedback_bridge, sender=_no_send)
    docs_before = sorted(p.name for p in docs.iterdir())

    first = recover_once(_cfb_condition(5, 6), root=root, state_dir=state, dry_run=False, send_telegram=True, cfb_runner=cfb)
    second = recover_once(_cfb_condition(5, 6), root=root, state_dir=state, dry_run=False, send_telegram=True, cfb_runner=cfb)

    assert first["actions"][0]["status"] == "lineage-blocked"
    assert first["actions"][0]["reason_code"] == LEGACY_LINEAGE_AMBIGUOUS
    assert second["actions"][0]["status"] == "lineage-blocked"
    ledger = json.loads((state / "production-v1-offpath-recovery-ledger.json").read_text(encoding="utf-8"))
    blocked = [item for item in ledger["actions"] if item["kind"] == "completion_feedback_blocked"]
    assert len(blocked) == 1
    assert blocked[0]["action_key"] == f"cfb-blocked:{REPO}#5:{LEGACY_LINEAGE_AMBIGUOUS}"
    assert not any(item.get("action_key") == f"cfb:{REPO}#5" for item in ledger["actions"])
    assert sorted(p.name for p in docs.iterdir()) == docs_before
    assert sorted(p.name for p in state.iterdir()) == ["production-v1-offpath-recovery-ledger.json"]


def test_completion_run_records_its_lineage(layout, monkeypatch):
    root, docs, state = layout
    _goal, slice_ref = _habit_like(docs, state)
    observation = _observation(issue=7, pr=8, work_item=GOAL_WORK_ITEM, source_run=GOAL_RUN, proposal="OPS-V1")
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    result = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=False, send_telegram=False)
    assert result["result"] == "prepared"
    run = json.loads(Path(result["production_v1_run"]["path"]).read_text(encoding="utf-8"))
    assert run["lineage"]["parent_run_id"] == GOAL_RUN
    assert run["lineage"]["parent_handoff_ref"] == slice_ref
    assert run["lineage"]["source_issue_number"] == 7
    assert run["lineage"]["source_pull_request_number"] == 8
    assert run["lineage"]["parent_handoff_id"].startswith("HO-")
    assert result["receipt_path"] == "state:completion-feedback-IDEA-TEST-001-issue-7.json"
    assert result["receipt_path"] in run["source_artifact_refs"]
    assert not (docs / "completion-feedback-IDEA-TEST-001-issue-7.json").exists()
    receipt = json.loads((state / "completion-feedback-IDEA-TEST-001-issue-7.json").read_text(encoding="utf-8"))
    assert receipt["lineage"]["run_id"] == GOAL_RUN
    assert "handoff" not in receipt["lineage"]


def test_hold_blocks_bridge_mutation_but_allows_preview(layout, monkeypatch):
    root, docs, state = layout
    _habit_like(docs, state)
    observation = _observation(issue=7, pr=8, work_item=GOAL_WORK_ITEM, source_run=GOAL_RUN)
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: observation)
    set_completion_feedback_hold(state, reason="runtime hardening deploy")
    state_before = sorted(p.name for p in state.iterdir())
    docs_before = sorted(p.name for p in docs.iterdir())

    held = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=False, send_telegram=True, sender=_no_send)
    preview = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=True)

    assert held["result"] == "held"
    assert held["hold"]["reason"] == "runtime hardening deploy"
    assert preview["result"] == "dry-run"
    assert sorted(p.name for p in state.iterdir()) == state_before
    assert sorted(p.name for p in docs.iterdir()) == docs_before


def test_hold_stops_watcher_before_the_bridge(layout):
    _root, _docs, state = layout
    set_completion_feedback_hold(state, reason="deploy")

    def must_not_run(**_kwargs):
        raise AssertionError("bridge must not run while held")

    result = recover_once(_cfb_condition(7, 8), state_dir=state, dry_run=False, send_telegram=True, cfb_runner=must_not_run)
    assert result["actions"][0]["status"] == "held"
    assert not (state / "production-v1-offpath-recovery-ledger.json").exists()


def test_hold_release_and_fail_closed_on_unreadable(layout, capsys):
    _root, _docs, state = layout
    assert completion_feedback_hold(state) is None
    assert hold_main(["--state-dir", str(state), "hold", "--reason", "deploy"]) == 0
    assert completion_feedback_hold(state)["reason"] == "deploy"
    assert oct((state / HOLD_FILENAME).stat().st_mode & 0o777) == "0o600"
    released = release_completion_feedback_hold(state)
    assert released["previous"]["reason"] == "deploy"
    assert completion_feedback_hold(state) is None
    (state / HOLD_FILENAME).write_text("{not json", encoding="utf-8")
    assert completion_feedback_hold(state)["held"] is True
    capsys.readouterr()
    assert hold_main(["--state-dir", str(state), "status"]) == 0
    assert json.loads(capsys.readouterr().out)["held"] is True
    assert is_runtime_state_name(HOLD_FILENAME)
