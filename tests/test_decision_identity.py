import pytest

from scripts.completion_feedback_bridge import build_decision_context, generate_next_slice, handoff_identity
from scripts.decision_identity import build_decision_id, criteria_identities, machine_token
from scripts.m8_telegram_live_trial import (
    LiveTrialError,
    M8_DECISION_ID_MAX_BYTES,
    require_m8_callback_decision_id,
    sanitize_m8_decision_id,
)


def _identity(product_id="IDEA-TEST-001", issue_number=7, work_item_id="WI-GOAL"):
    return {
        "product_id": product_id,
        "repository": "kyamada1928/ExampleProduct",
        "issue_number": issue_number,
        "pull_request_number": issue_number + 1,
        "merge_sha": "d" * 40,
        "completion_key": "ck",
        "work_item_id": work_item_id,
        "issue_title": "Example slice",
    }


def _handoff(acs, *, work_item_id="WI-GOAL", product_id="IDEA-TEST-001", title="Example Goal"):
    return {
        "product_id": product_id,
        "work_item_id": work_item_id,
        "source_run": "run-goal",
        "title": title,
        "acceptance_criteria": acs,
        "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY [X]: API"],
    }


def _decision_for(handoff, *, handoff_ref="docs/goal-common-handoff.json", identity=None, completed=()):
    identity = identity or _identity(product_id=handoff["product_id"])
    proposal = generate_next_slice(
        handoff=handoff,
        observation={"completed_acceptance_criteria": list(completed)},
        identity=identity,
        handoff_ref=handoff_ref,
    )
    context = build_decision_context(identity=identity, handoff=handoff, proposal=proposal, source_run="cfb-run")
    require_m8_callback_decision_id(context["decision_id"])
    return proposal, context


def _assert_transport_safe(decision_id):
    assert require_m8_callback_decision_id(decision_id) == decision_id
    assert decision_id.isascii()
    assert len(decision_id.encode("utf-8")) <= M8_DECISION_ID_MAX_BYTES
    assert decision_id.startswith("DEC-CFB-")


def test_ac_prefixed_criterion_keeps_its_label_identity():
    proposal, context = _decision_for(_handoff(["AC2 Eligibility: fail-closed gates."]))
    assert proposal["criterion_key"] == "AC2-Eligibility"
    assert proposal["source_criterion"]["source"] == "label"
    assert context["decision_id"] == "DEC-CFB-IDEA-TEST-001-7-AC2-Eligibility"


@pytest.mark.parametrize(
    "criterion",
    [
        "Plan the candidate and bind the plan to the candidate version.",
        "候補ごとに計画を作成し、候補のバージョンに紐付ける。",
        "Plan: bind the plan / candidate's version; don't re-plan (v2) — ok?",
        "Plan 🚀 the candidate ✅ and bind it 🔒.",
    ],
)
def test_plain_criteria_get_a_derived_machine_identity(criterion):
    proposal, context = _decision_for(_handoff([criterion]))
    assert proposal["source_criterion"]["source"] == "derived"
    assert proposal["criterion_key"].startswith("C1-")
    assert machine_token(proposal["criterion_key"]) == proposal["criterion_key"]
    _assert_transport_safe(context["decision_id"])
    assert criterion not in context["decision_id"]
    assert proposal["acceptance_criteria"][0] == criterion
    assert context["work_item_id"] == f"WI-GOAL-NEXT-{proposal['criterion_key']}"


def test_very_long_criterion_yields_a_bounded_identity():
    criterion = "One safe operational cycle completes " * 120
    proposal, context = _decision_for(_handoff([criterion]))
    _assert_transport_safe(context["decision_id"])
    assert len(proposal["criterion_key"]) <= 32
    assert len(proposal["title"]) < 200


def test_same_display_text_in_different_handoffs_gets_distinct_ids():
    text = "Generate a version-bound plan."
    first, first_context = _decision_for(_handoff([text], work_item_id="WI-A"), handoff_ref="docs/a-common-handoff.json")
    second, second_context = _decision_for(_handoff([text], work_item_id="WI-B"), handoff_ref="docs/b-common-handoff.json")
    assert first["criterion_key"] != second["criterion_key"]
    assert first_context["decision_id"] != second_context["decision_id"]


def test_same_canonical_criterion_is_deterministic():
    handoff = _handoff(["Generate a version-bound plan.", "Validate the plan."])
    first = _decision_for(handoff)
    second = _decision_for(dict(handoff, title="Renamed goal"))
    assert first[1]["decision_id"] == second[1]["decision_id"]
    assert first[0]["criterion_key"] == second[0]["criterion_key"]


def test_same_text_in_different_products_or_runs_does_not_collide():
    text = "Generate a version-bound plan."
    ids = {
        _decision_for(_handoff([text], product_id="IDEA-A"), identity=_identity(product_id="IDEA-A"))[1]["decision_id"],
        _decision_for(_handoff([text], product_id="IDEA-B"), identity=_identity(product_id="IDEA-B"))[1]["decision_id"],
        _decision_for(_handoff([text], product_id="IDEA-A"), identity=_identity(product_id="IDEA-A", issue_number=9))[1]["decision_id"],
    }
    assert len(ids) == 3


def test_duplicate_criteria_in_one_handoff_are_distinct():
    entries = criteria_identities(["Same sentence.", "Same sentence.", "AC1 X: a", "AC1 X: b"], handoff_id="HO-1")
    keys = [entry["criterion_key"] for entry in entries]
    assert len(set(keys)) == 4
    assert [entry["source"] for entry in entries] == ["derived"] * 4


def test_explicit_criterion_id_is_used():
    entries = criteria_identities([{"criterion_id": "PLAN-1", "text": "Plan it."}, {"id": "bad id!", "text": "x"}], handoff_id="HO-1")
    assert (entries[0]["criterion_key"], entries[0]["source"]) == ("PLAN-1", "explicit")
    assert entries[1]["source"] == "derived"


@pytest.mark.parametrize(
    "issue_number,label,decision_id",
    [
        (1, "AC1 Discovery", "DEC-CFB-IDEA-2026-002-1-AC1-Discovery"),
        (3, "AC2 Eligibility", "DEC-CFB-IDEA-2026-002-3-AC2-Eligibility"),
    ],
)
def test_recorded_legacy_identities_are_unchanged(issue_number, label, decision_id):
    handoff = _handoff([f"{label}: legacy criterion."], work_item_id="HUMAN-PROPOSAL-IDEA-2026-002-COMMON-HANDOFF", product_id="IDEA-2026-002")
    identity = _identity(product_id="IDEA-2026-002", issue_number=issue_number, work_item_id="HUMAN-PROPOSAL-IDEA-2026-002-COMMON-HANDOFF")
    proposal, context = _decision_for(handoff, identity=identity)
    legacy = sanitize_m8_decision_id(f"DEC-CFB-IDEA-2026-002-{issue_number}-{sanitize_m8_decision_id(label)}")
    assert context["decision_id"] == decision_id == legacy
    assert proposal["proposal_id"] == f"NEXT-IDEA-2026-002-{label}-{issue_number}"
    assert proposal["source_ac_id"] == label
    assert context["work_item_id"] == f"HUMAN-PROPOSAL-IDEA-2026-002-COMMON-HANDOFF-NEXT-{sanitize_m8_decision_id(label)}"


def test_legacy_proposal_without_criterion_key_keeps_its_id():
    context = build_decision_context(
        identity=_identity(product_id="BOOKSHELF", issue_number=77),
        handoff={"title": "BookShelf"},
        proposal={"source_ac_id": "AC3", "proposal_id": "P", "title": "T", "objective": "O", "acceptance_criteria": ["c"]},
        source_run="r",
    )
    assert context["decision_id"] == "DEC-CFB-BOOKSHELF-77-AC3"


def test_build_decision_id_is_bounded_and_collision_resistant():
    long_a = build_decision_id("DEC-CFB", "IDEA-TEST-001", 7, "X" * 80, canonical={"k": "a"})
    long_b = build_decision_id("DEC-CFB", "IDEA-TEST-001", 7, "X" * 80, canonical={"k": "b"})
    unsafe = build_decision_id("DEC-CFB", "IDEA-TEST-001", 7, "日本語")
    for decision_id in (long_a, long_b, unsafe):
        _assert_transport_safe(decision_id)
    assert long_a != long_b
    with pytest.raises(ValueError):
        build_decision_id("DEC CFB", "x")


def test_callback_validation_is_not_weakened():
    for bad in ("DEC CFB 1", "DEC-CFB-候補", "DEC-" + "x" * 60, ""):
        with pytest.raises(LiveTrialError):
            require_m8_callback_decision_id(bad)


def test_handoff_identity_feeds_criterion_identity_not_title():
    handoff = _handoff(["Plan it."])
    renamed = dict(handoff, title="Other")
    ref = "docs/goal-common-handoff.json"
    assert handoff_identity(handoff, ref) == handoff_identity(renamed, ref)
    assert criteria_identities(["Plan it."], handoff_id=handoff_identity(handoff, ref)) == criteria_identities(
        ["Plan it."], handoff_id=handoff_identity(renamed, ref)
    )


def test_recovery_incident_with_non_ascii_reason_is_transport_safe(tmp_path):
    from scripts.production_v1_offpath_recovery import HUMAN_RECOVERY_REQUIRED, recover_once

    def observations(reason):
        return {
            "conditions": [{"code": "loop_blocked", "classification": HUMAN_RECOVERY_REQUIRED, "detail": {"block_reason": reason}}],
            "identity": {"count": 0, "candidates": []},
            "unconsumed_completions": [],
            "merge_invalidations": [],
            "human_wait": None,
            "observed_at": "2026-10-02T00:00:00Z",
        }

    japanese = recover_once(observations("判断が保留されています"), state_dir=tmp_path, dry_run=True)
    ascii_reason = recover_once(observations("product decision deferred"), state_dir=tmp_path, dry_run=True)
    japanese_action = japanese["actions"][0]
    assert require_m8_callback_decision_id(japanese_action["decision_id"])
    assert japanese_action["incident_key"].isascii()
    legacy_key = sanitize_m8_decision_id(f"loop_blocked-{sanitize_m8_decision_id('product decision deferred')}")[:40]
    assert ascii_reason["actions"][0]["incident_key"] == legacy_key
