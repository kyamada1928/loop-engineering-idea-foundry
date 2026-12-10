import json

import pytest

from scripts.m8_callback_ingress import ingest_callback_event, load_product_decision_observations
from scripts.product_decision_invalidation import (
    invalidate_unconsumed_selection,
    reissued_decision_id,
)
from scripts.product_decisions import ProductDecisionError, append_decision
from scripts.production_v1_runner import advance_run, create_run
from scripts.production_v1_supervisor import supervise_once


def _selected_decision():
    return {
        "schema_version": 1,
        "decision_id": "DEC-HABIT-OPS-V1",
        "decision_type": "existing_product_improvement_selection",
        "target": {
            "track": "existing-product",
            "product_id": "IDEA-2026-002",
            "proposal_id": "HABIT-OPS-V1",
            "repository": "kyamada1928/example-habit-tracker",
        },
        "result": "selected",
        "human_actor": {"kind": "discord_user", "id": "1000000000000000004"},
        "source_run": "human-goal-IDEA-2026-002-habit-ops-v1",
        "work_item_id": "GOAL-IDEA-2026-002-HABIT-OPS-V1",
        "proposal": {"proposal_id": "HABIT-OPS-V1", "title": "HABIT Operations Loop V1"},
        "product": {"product_id": "IDEA-2026-002", "name": "Example Habit Tracker"},
        "observed_at": "2026-09-30T14:34:04Z",
        "provenance": {
            "transport": "discord",
            "callback_action": "approve",
            "prompt_message": {
                "provider": "discord",
                "messageId": "1000000000000000015",
                "channelId": "1000000000000000009",
                "guildId": "1000000000000000005",
            },
        },
    }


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
        "decision_id": "DEC-HABIT-OPS-V1",
        "proposal": {"proposal_id": "HABIT-OPS-V1", "title": "HABIT Operations Loop V1", "objective": "Keep the loop human-gated."},
    }
    return run


def test_unconsumed_selected_decision_is_invalidated_without_rewriting_it(tmp_path):
    log_path = tmp_path / "m8-telegram-product-decisions-log.json"
    first = append_decision([], _selected_decision())
    original = json.dumps(first["log"], sort_keys=True)
    log_path.write_text(json.dumps(first["log"]) + "\n", encoding="utf-8")

    audit = invalidate_unconsumed_selection(
        state_dir=tmp_path,
        decision_log_path=log_path,
        decision_id="DEC-HABIT-OPS-V1",
        run=_waiting_run(),
        now="2026-10-01T00:00:00Z",
    )

    assert json.dumps(json.loads(log_path.read_text(encoding="utf-8")), sort_keys=True) == original
    assert audit["reason"] == "human-disputed-unconsumed-selection"
    assert audit["original_interaction_technically_valid"] is True
    assert audit["human_later_disputed_intent"] is True
    assert audit["selection_consumed"] is False
    assert audit["product_authority_granted"] is False
    assert audit["original_result"] == "selected"
    assert audit["human_actor"]["id"] == "1000000000000000004"
    assert audit["provenance"]["prompt_message"]["messageId"] == "1000000000000000015"
    stored = json.loads((tmp_path / "m8-product-decision-invalidations.json").read_text(encoding="utf-8"))
    assert stored == [audit]
    again = invalidate_unconsumed_selection(
        state_dir=tmp_path,
        decision_log_path=log_path,
        decision_id="DEC-HABIT-OPS-V1",
        run=_waiting_run(),
    )
    assert again == audit
    assert len(json.loads((tmp_path / "m8-product-decision-invalidations.json").read_text(encoding="utf-8"))) == 1


def test_invalidated_selection_is_not_consumed_and_reissue_uses_a_new_id(tmp_path):
    run = _waiting_run()
    observations = {
        "product_decisions": [
            {
                "decision_id": "DEC-HABIT-OPS-V1",
                "result": "selected",
                "source_run": run["run_id"],
            }
        ],
        "invalidated_product_decision_ids": ["DEC-HABIT-OPS-V1"],
        "fleet_status": "ACTIVE",
    }

    result = supervise_once(run, observations, root=tmp_path)

    assert result["run"]["state"] == "WAITING_PRODUCT_DECISION"
    assert result["run"]["human_decisions"] == {}
    assert result["trusted_event"] is None
    assert reissued_decision_id("DEC-HABIT-OPS-V1") == "DEC-HABIT-OPS-V1-R2"
    assert reissued_decision_id("DEC-HABIT-OPS-V1-R2") == "DEC-HABIT-OPS-V1-R3"


def test_invalidated_target_can_accept_a_fresh_decision_id():
    first = append_decision([], _selected_decision())
    fresh = _selected_decision()
    fresh["decision_id"] = "DEC-HABIT-OPS-V1-R2"
    fresh["result"] = "rejected"
    fresh["observed_at"] = "2026-10-01T01:00:00Z"

    with pytest.raises(ProductDecisionError, match="conflicting duplicate decision"):
        append_decision(first["log"], fresh)

    appended = append_decision(first["log"], fresh, invalidated_decision_ids={"DEC-HABIT-OPS-V1"})

    assert appended["status"] == "appended"
    assert [item["decision_id"] for item in appended["log"]] == ["DEC-HABIT-OPS-V1", "DEC-HABIT-OPS-V1-R2"]
    assert appended["log"][0]["result"] == "selected"
    assert appended["log"][1]["result"] == "rejected"


def test_ingress_reissue_after_invalidation_does_not_copy_the_old_result(tmp_path):
    log_path = tmp_path / "m8-telegram-product-decisions-log.json"
    context_path = tmp_path / "pending.json"
    first = append_decision([], _selected_decision())
    log_path.write_text(json.dumps(first["log"]) + "\n", encoding="utf-8")
    invalidate_unconsumed_selection(
        state_dir=tmp_path,
        decision_log_path=log_path,
        decision_id="DEC-HABIT-OPS-V1",
        run=_waiting_run(),
    )
    context = {
        "decision_id": "DEC-HABIT-OPS-V1-R2",
        "decision_type": "existing_product_improvement_selection",
        "run_id": "human-goal-IDEA-2026-002-habit-ops-v1",
        "source_run": "human-goal-IDEA-2026-002-habit-ops-v1",
        "work_item_id": "GOAL-IDEA-2026-002-HABIT-OPS-V1",
        "target": _selected_decision()["target"],
        "product": _selected_decision()["product"],
        "proposal": _selected_decision()["proposal"],
        "repository": {"full_name": "kyamada1928/example-habit-tracker"},
        "observed_at": "2026-10-01T01:00:00Z",
    }
    context_path.write_text(json.dumps(context) + "\n", encoding="utf-8")

    result = ingest_callback_event(
        "m8:v1:defer:DEC-HABIT-OPS-V1-R2",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "telegram", "messageId": "900"},
        human_actor={"kind": "telegram_user", "id": "1"},
        observed_at="2026-10-01T01:00:00Z",
    )

    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "deferred"
    assert result["decision"]["decision_id"] == "DEC-HABIT-OPS-V1-R2"
    observations = load_product_decision_observations(log_path)
    assert "DEC-HABIT-OPS-V1" in observations["invalidated_product_decision_ids"]
    assert observations["product_decisions"][0]["result"] == "selected"
