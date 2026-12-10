import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts.issue_ready_scope_supersession import supersede_deferred_issue_ready
from scripts.production_v1_issue_ready import (
    IssueReadyError,
    ingest_issue_ready_callback,
    issue_ready_prompt_text,
    maybe_send_issue_ready_prompt,
)
from scripts.production_v1_runner import advance_run, create_run
from scripts.production_v1_supervisor import supervise_once
from scripts.runtime_state import resolve_artifact_ref


OLD_DECISION_ID = "DEC-PV1-ISSUE-READY-human-goal-IDEA-2026-002-habit-ops-v1"
NEW_DECISION_ID = f"{OLD_DECISION_ID}-S1"
RUN_ID = "human-goal-IDEA-2026-002-habit-ops-v1"
OLD_MESSAGE_ID = "1000000000000000017"
CARD_ACTIVE_AT = datetime(2026, 10, 1, 1, 22, tzinfo=timezone.utc)
CARD_EXPIRED_AT = datetime(2026, 10, 2, 1, 22, tzinfo=timezone.utc)


def _write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _blocked_run():
    run = create_run(
        run_id=RUN_ID,
        run_type="existing-project",
        work_item_id="GOAL-IDEA-2026-002-HABIT-OPS-V1",
        repository="kyamada1928/example-habit-tracker",
        product_id="IDEA-2026-002",
        proposal_id="HABIT-OPS-V1",
    )
    run["pending_decision_context"] = {
        "decision_id": "DEC-HABIT-OPS-V1-R2",
        "decision_type": "existing_product_improvement_selection",
        "run_id": RUN_ID,
        "source_run": RUN_ID,
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "IDEA-2026-002", "name": "Example Habit Tracker"},
        "proposal": {
            "proposal_id": "HABIT-OPS-V1",
            "title": "HABIT Operations Loop V1 S1: Observe",
            "program": "HABIT Operations Loop V1",
            "slice": "S1 Observe",
            "objective": "Implement only the Observe foundation.",
            "acceptance_criteria": [
                "every observed candidate receives exactly one canonical candidate id",
                "candidate does not automatically advance into S2 Plan",
            ],
            "out_of_scope": ["S2 Plan", "S6 Publish", "channel live publishing"],
            "risks": ["This slice could be widened into a publish path."],
            "dependencies": ["Completed AC1 and AC2 remain in place."],
        },
        "repository": {"full_name": "kyamada1928/example-habit-tracker"},
    }
    run = advance_run(run, decisions={"product": "selected"}, observations={"fleet_status": "ACTIVE"})
    run = advance_run(run, decisions={"agent_ready": "deferred"})
    run["issue_ready_gate"] = {
        "telegram_send_state": "sent",
        "telegram": {"provider": "discord", "messageId": OLD_MESSAGE_ID, "channelId": "1000000000000000009"},
    }
    return run


def _deferred_decision():
    return {
        "schema_version": 1,
        "decision_id": OLD_DECISION_ID,
        "decision_type": "agent_ready_confirmation",
        "run_id": RUN_ID,
        "source_run": RUN_ID,
        "work_item_id": "GOAL-IDEA-2026-002-HABIT-OPS-V1",
        "proposal_id": "HABIT-OPS-V1",
        "repository": "kyamada1928/example-habit-tracker",
        "result": "deferred",
        "observed_at": "2026-09-30T16:12:41Z",
        "human_actor": {"kind": "discord_user", "id": "1000000000000000004"},
        "provenance": {"prompt_message": {"provider": "discord", "messageId": OLD_MESSAGE_ID}},
        "authorities": {
            "github_issue_create_authorized": False,
            "agent_ready_authorized": False,
            "write_approval_granted": False,
            "merge_approval_granted": False,
        },
    }


def _observations(decision):
    return {
        "issue_ready_decisions": [decision],
        "superseded_issue_ready_decision_ids": [OLD_DECISION_ID],
        "issue_ready_scope_supersessions": [
            {
                "decision_id": OLD_DECISION_ID,
                "reissued_decision_id": NEW_DECISION_ID,
                "original_result": "deferred",
            }
        ],
        "fleet_status": "ACTIVE",
    }


def test_supersede_preserves_deferred_record_and_does_not_grant_approval(tmp_path):
    log_path = tmp_path / "production-v1-issue-ready-decisions-log.json"
    original = [_deferred_decision()]
    _write_json(log_path, original)
    run = _blocked_run()

    audit = supersede_deferred_issue_ready(
        state_dir=tmp_path,
        decision_log_path=log_path,
        decision_id=OLD_DECISION_ID,
        run=run,
        now="2026-10-01T01:21:00Z",
    )

    assert json.loads(log_path.read_text(encoding="utf-8")) == original
    assert audit["decision_id"] == OLD_DECISION_ID
    assert audit["reissued_decision_id"] == NEW_DECISION_ID
    assert audit["reason"] == "scope-superseded"
    assert audit["original_result"] == "deferred"
    assert audit["consumed_as_new_scope_approval"] is False
    assert audit["agent_ready_authorized"] is False
    assert audit["github_issue_create_authorized"] is False
    assert audit["original_message_id"] == OLD_MESSAGE_ID


def test_supervisor_reopens_superseded_defer_without_creating_an_issue(tmp_path):
    run = _blocked_run()

    result = supervise_once(run, _observations(_deferred_decision()), root=tmp_path)

    reopened = result["run"]
    assert reopened["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert "agent_ready" not in reopened["human_decisions"]
    assert reopened["human_decisions"]["product"] == "selected"
    assert not (reopened.get("external_identities") or {}).get("github_issue_number")
    assert reopened["issue_ready_gate"]["decision_id"] == NEW_DECISION_ID
    assert reopened["issue_ready_gate"]["scope_reissue_pending"] is True
    assert reopened["pending_decision_context"]["issue_ready_decision_id"] == NEW_DECISION_ID
    preview = resolve_artifact_ref(reopened["artifact_refs"]["issue_preview"], root=tmp_path).read_text(encoding="utf-8")
    assert "HABIT Operations Loop V1 S1: Observe" in preview
    assert "S6 Publish" in preview
    assert "Build the whole operations loop." not in preview


def test_supervisor_keeps_an_ordinary_defer_blocked(tmp_path):
    run = _blocked_run()
    observations = _observations(_deferred_decision())
    observations["superseded_issue_ready_decision_ids"] = []
    observations["issue_ready_scope_supersessions"] = []

    result = supervise_once(run, observations, root=tmp_path)

    assert result["run"]["state"] == "BLOCKED"
    assert result["run"]["block_reason"] == "agent:ready confirmation deferred"
    assert result["run"]["human_decisions"]["agent_ready"] == "deferred"


def test_superseded_message_cannot_be_consumed_and_new_ready_is_a_new_decision(tmp_path):
    log_path = tmp_path / "production-v1-issue-ready-decisions-log.json"
    context_path = tmp_path / "pending-issue-ready.json"
    _write_json(log_path, [_deferred_decision()])
    run = _blocked_run()
    supersede_deferred_issue_ready(
        state_dir=tmp_path,
        decision_log_path=log_path,
        decision_id=OLD_DECISION_ID,
        run=run,
        now="2026-10-01T01:21:00Z",
    )
    _write_json(
        context_path,
        {
            "run_id": RUN_ID,
            "source_run": RUN_ID,
            "work_item_id": run["work_item_id"],
            "proposal_id": run["proposal_id"],
            "repository": run["repository"],
            "issue_ready_decision_id": NEW_DECISION_ID,
            "telegram": {"provider": "discord", "messageId": "1555000000000000001"},
            "accepted_message_ids": ["1555000000000000001"],
            "superseded_telegram": {"provider": "discord", "messageId": OLD_MESSAGE_ID},
        },
    )

    with pytest.raises(IssueReadyError, match="scope-superseded"):
        ingest_issue_ready_callback(
            f"pv1:issue:ready:{RUN_ID}",
            pending_context_path=context_path,
            decision_log_path=log_path,
            message_reference={"provider": "discord", "messageId": OLD_MESSAGE_ID},
            human_actor={"kind": "discord_user", "id": "1000000000000000004"},
        )

    ingested = ingest_issue_ready_callback(
        f"pv1:issue:ready:{RUN_ID}",
        pending_context_path=context_path,
        decision_log_path=log_path,
        message_reference={"provider": "discord", "messageId": "1555000000000000001"},
        human_actor={"kind": "discord_user", "id": "1000000000000000004"},
    )
    log = json.loads(log_path.read_text(encoding="utf-8"))

    assert log[0]["decision_id"] == OLD_DECISION_ID
    assert log[0]["result"] == "deferred"
    assert ingested["decision"]["decision_id"] == NEW_DECISION_ID
    assert ingested["decision"]["result"] == "ready"
    assert ingested["decision"]["authorities"]["agent_ready_authorized"] is True
    assert [item["result"] for item in log] == ["deferred", "ready"]


class _Sender:
    def __init__(self):
        self.sent = []

    def send(self, prompt):
        self.sent.append(prompt["text"])
        return {
            "provider": "discord",
            "messageId": "1555000000000000002",
            "channelId": "1000000000000000009",
            "guildId": "1000000000000000005",
            "createdAt": "2026-10-01T01:21:00Z",
            "expiresAt": "2026-10-02T01:21:00Z",
            "fingerprint": "sha256:abc",
        }


def test_fresh_s1_card_is_sent_once_and_names_the_slice(tmp_path):
    run = _blocked_run()
    reopened = supervise_once(run, _observations(_deferred_decision()), root=tmp_path)["run"]
    ledger = {
        "schema_version": 1,
        "notifications": [
            {
                "decision_id": OLD_DECISION_ID,
                "gate": "issue_ready",
                "run_id": RUN_ID,
                "status": "processed",
                "terminal_reason": "issue_ready",
                "transport": "discord",
                "notification_id": "ntf:old",
                "delivery": {"message_id": OLD_MESSAGE_ID, "state": "resolved", "transport": "discord"},
            }
        ],
    }
    _write_json(tmp_path / "production-v1-telegram-notification-ledger.json", ledger)
    sender = _Sender()

    authority = {"ok": True, "authority_transport": "discord"}
    sent = maybe_send_issue_ready_prompt(
        reopened, root=tmp_path, state_dir=tmp_path, sender=sender.send, authority=authority, now=CARD_ACTIVE_AT
    )
    again = maybe_send_issue_ready_prompt(
        sent["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send, authority=authority, now=CARD_ACTIVE_AT
    )
    text = sender.sent[0]
    notifications = json.loads((tmp_path / "production-v1-telegram-notification-ledger.json").read_text())["notifications"]

    assert sent["send_status"] == "sent"
    assert again["send_status"] == "already_sent"
    assert len(sender.sent) == 1
    assert "Product: Example Habit Tracker" in text
    assert "Program: HABIT Operations Loop V1" in text
    assert "Slice: S1 Observe" in text
    assert "Issue title:" in text
    assert "HABIT Operations Loop V1 S1: Observe" in text
    assert "Scope:" in text
    assert "Implement only the Observe foundation." in text
    assert "Acceptance Criteria:" in text
    assert "exactly one canonical candidate id" in text
    assert "Out of Scope:" in text
    assert "S2 Plan" in text
    assert "channel live publishing" in text
    assert "not approval" in text
    assert notifications[0]["status"] == "processed"
    assert notifications[0]["decision_id"] == OLD_DECISION_ID
    assert notifications[-1]["decision_id"] == NEW_DECISION_ID
    assert notifications[-1]["status"] == "pending"
    assert sent["run"]["issue_ready_gate"]["scope_reissue_pending"] is False
    assert issue_ready_prompt_text(reopened).count("Production V1 — Issue Review") == 1


def test_expired_fresh_card_with_a_foreign_fingerprint_is_not_redelivered(tmp_path):
    reopened = supervise_once(_blocked_run(), _observations(_deferred_decision()), root=tmp_path)["run"]
    sender = _Sender()
    authority = {"ok": True, "authority_transport": "discord"}
    sent = maybe_send_issue_ready_prompt(
        reopened, root=tmp_path, state_dir=tmp_path, sender=sender.send, authority=authority, now=CARD_ACTIVE_AT
    )

    expired = maybe_send_issue_ready_prompt(
        sent["run"], root=tmp_path, state_dir=tmp_path, sender=sender.send, authority=authority, now=CARD_EXPIRED_AT
    )

    assert expired["send_status"] == "blocked"
    assert expired["reason"] == "fingerprint-mismatch"
    assert len(sender.sent) == 1
