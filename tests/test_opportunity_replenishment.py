import hashlib
import json
from pathlib import Path

import pytest

from scripts.opportunity_replenishment import (
    BASELINE_SOURCE_IDS,
    REPLENISHED_CATALOG_FILE,
    replenish_source_opportunities,
    source_proposals_from_catalog,
)
from scripts.production_v1_continuous_loop import continuous_loop_once, load_loop_state
from scripts.production_v1_runner import load_state
from tests.test_production_v1_supervisor import (
    _blocked_duplicate_006,
    _complete_run_007,
    _write_json,
    _write_state,
)


def write_bookshelf_evidence(
    root,
    *,
    unimplemented=None,
    future=None,
    remaining=None,
):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    unimplemented = list(
        unimplemented
        if unimplemented is not None
        else [
            "課金",
            "5冊本棚のUI完全対応",
            "Sign in with Apple完全対応",
            "DM",
            "openBDによるISBN補完の本実装",
            "既存本棚の編集画面",
        ]
    )
    future = list(
        future
        if future is not None
        else [
            "`shelves.random_key` を追加し、ランダム本棚取得をDB効率のよい方式へ変更",
            "管理者向け通報レビュー画面",
        ]
    )
    remaining = list(
        remaining
        if remaining is not None
        else [
            "Sign in with Appleはインターフェース準備のみ",
            "本検索の高度な重複候補提示、自動マージは未実装",
        ]
    )
    (root / "README.md").write_text(
        "\n".join(
            [
                "# となりの本棚",
                "",
                "## 未実装",
                "",
                *[f"- {item}" for item in unimplemented],
                "",
                "## 今後の拡張予定",
                "",
                *[f"- {item}" for item in future],
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "implementation_summary.md").write_text(
        "\n".join(["# 実装サマリ", "", "## 残課題", "", *[f"- {item}" for item in remaining], ""]) + "\n",
        encoding="utf-8",
    )
    return root


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_replenishment_skips_baseline_lineage_and_binds_evidence(tmp_path):
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf")
    catalog_path = tmp_path / "docs" / REPLENISHED_CATALOG_FILE

    result = replenish_source_opportunities(repository_path=bookshelf, catalog_path=catalog_path)

    ids = [item["proposal_id"] for item in result["opportunities"]]
    problems = [item["problem"] for item in result["opportunities"]]
    assert result["status"] == "replenished"
    assert catalog_path.exists()
    assert not set(BASELINE_SOURCE_IDS) & set(ids)
    assert "EVO-007" in ids
    assert any("課金" in item["source_text"] or "billing" in item["problem"].lower() for item in result["opportunities"])
    assert "既存本棚の編集画面" not in problems
    assert all(item["evidence"] for item in result["opportunities"])
    assert all(item["source_identity"] for item in result["opportunities"])
    assert all(item["evidence_fingerprint"] for item in result["opportunities"])
    first = result["opportunities"][0]
    assert "README.md" in " ".join(first["evidence"]) or "implementation_summary.md" in " ".join(first["evidence"])


def test_replenishment_is_idempotent_for_the_same_evidence(tmp_path):
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf")
    catalog_path = tmp_path / REPLENISHED_CATALOG_FILE

    first = replenish_source_opportunities(repository_path=bookshelf, catalog_path=catalog_path)
    second = replenish_source_opportunities(repository_path=bookshelf, catalog_path=catalog_path)

    assert first["opportunities"] == second["opportunities"]
    assert [item["proposal_id"] for item in first["opportunities"]] == [item["proposal_id"] for item in second["opportunities"]]
    assert [item["source_identity"] for item in first["opportunities"]] == [item["source_identity"] for item in second["opportunities"]]
    persisted = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert persisted["opportunities"] == first["opportunities"]


def test_replenishment_respects_implemented_exclusions(tmp_path):
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf")
    catalog_path = tmp_path / REPLENISHED_CATALOG_FILE
    first = replenish_source_opportunities(repository_path=bookshelf, catalog_path=catalog_path)
    billing = next(item for item in first["opportunities"] if "課金" in item["source_text"] or "billing" in item["problem"].lower())

    eligible = source_proposals_from_catalog(
        first["catalog"],
        exclusions={billing["proposal_id"], billing["source_identity"]},
    )
    remaining_ids = {item["proposal_id"] for item in eligible}
    assert billing["proposal_id"] not in remaining_ids
    assert remaining_ids


def test_replenishment_without_evidence_stays_empty(tmp_path):
    catalog_path = tmp_path / REPLENISHED_CATALOG_FILE
    missing = replenish_source_opportunities(repository_path=None, catalog_path=catalog_path)
    empty_repo = write_bookshelf_evidence(tmp_path / "BookShelf", unimplemented=[], future=[], remaining=[])
    none_left = replenish_source_opportunities(repository_path=empty_repo, catalog_path=catalog_path)

    assert missing["status"] == "no_evidence"
    assert missing["opportunities"] == []
    assert none_left["opportunities"] == []
    assert none_left["status"] in {"no_evidence", "no_new_opportunities"}


def test_replenishment_does_not_mutate_bookshelf(tmp_path):
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf")
    before = {_sha256(path): path.name for path in bookshelf.rglob("*") if path.is_file()}

    replenish_source_opportunities(repository_path=bookshelf, catalog_path=tmp_path / REPLENISHED_CATALOG_FILE)

    after = {_sha256(path): path.name for path in bookshelf.rglob("*") if path.is_file()}
    assert before == after


def _exhausted_loop_docs(docs):
    _write_state(docs / "production-v1-run-007-state.json", _complete_run_007())
    _write_state(docs / "production-v1-run-006-state.json", _blocked_duplicate_006())
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [{"decision_id": "DEC-PV1-007-PRODUCT-001", "source_run": "production-v1-20260824-007", "result": "selected"}],
    )
    _write_json(
        docs / "production-v1-continuous-loop-state.json",
        {
            "schema_version": 1,
            "state": "BLOCKED",
            "active_repository": "kyamada1928/BookShelf",
            "completed_run_observations": [
                {
                    "run_id": "production-v1-20260824-007",
                    "path": str(docs / "production-v1-run-007-state.json"),
                    "observed_at": "2026-09-05T10:09:26Z",
                }
            ],
            "consumed_decisions": [
                {
                    "decision_id": "DEC-PV1-007-PRODUCT-001",
                    "proposal_id": "PV1-EVO-011",
                    "recorded_at": "2026-09-05T10:09:26Z",
                    "run_id": "production-v1-20260824-007",
                    "semantics": "selected_completed",
                    "source_proposal_id": "EVO-006",
                    "work_item_id": "PV1-007-BOOKSHELF-EVO-011",
                }
            ],
            "candidate_attempts": 0,
            "pending_decision": None,
            "rejected_decisions": [],
            "not_implemented_decisions": [
                {
                    "decision_id": "DEC-PV1-006-PRODUCT-001",
                    "run_id": "production-v1-20260824-006",
                    "proposal_id": "PV1-EVO-010",
                    "source_proposal_id": "EVO-005",
                    "work_item_id": "PV1-006-BOOKSHELF-EVO-010",
                    "semantics": "duplicate_stale_not_implemented",
                    "product_result": "selected",
                }
            ],
            "not_selected_proposal_ids": [],
            "implemented_exclusions": [
                "EVO-001",
                "EVO-003",
                "EVO-004",
                "EVO-005",
                "EVO-006",
                "PV1-EVO-005",
                "PV1-EVO-006",
                "PV1-EVO-007",
                "PV1-EVO-008",
                "PV1-EVO-009",
                "PV1-EVO-011",
            ],
            "learning_context": None,
            "cooldown_reason": None,
            "block_reason": "no source-backed eligible candidate remains",
            "candidate_cycle_source_run": "production-v1-20260824-007",
            "updated_at": "2026-09-05T10:22:27Z",
        },
    )


def test_exhausted_catalog_without_evidence_stays_blocked(tmp_path):
    docs = tmp_path / "docs"
    _exhausted_loop_docs(docs)

    result = continuous_loop_once(docs, sender=lambda _prompt: {"message_id": "should-not-send"})
    loop = load_loop_state(docs)

    assert result["state"] == "BLOCKED"
    assert "no source-backed eligible candidate remains" in result["block_reason"]
    assert loop["block_reason"] == result["block_reason"]
    assert len(list(docs.glob("production-v1-run-008-state.json"))) == 0
    assert not (docs / REPLENISHED_CATALOG_FILE).exists() or json.loads((docs / REPLENISHED_CATALOG_FILE).read_text())["opportunities"] == []


def test_new_eligible_source_creates_run_008_and_telegram_once(tmp_path):
    docs = tmp_path / "docs"
    _exhausted_loop_docs(docs)
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf")
    sent = []

    first = continuous_loop_once(
        docs,
        product_repository_path=bookshelf,
        sender=lambda prompt: sent.append(prompt) or {"message_id": "tg-008"},
    )
    second = continuous_loop_once(
        docs,
        product_repository_path=bookshelf,
        sender=lambda prompt: sent.append(prompt) or {"message_id": "should-not-send-again"},
    )
    loop = load_loop_state(docs)
    run = load_state(docs / "production-v1-run-008-state.json")
    catalog = json.loads((docs / REPLENISHED_CATALOG_FILE).read_text(encoding="utf-8"))

    assert first["state"] == second["state"] == "WAITING_PRODUCT_DECISION"
    assert loop["block_reason"] is None
    assert loop["pending_decision"]["run_id"] == run["run_id"] == "production-v1-20260824-008"
    assert loop["pending_decision"]["source_proposal_id"] not in set(BASELINE_SOURCE_IDS)
    assert loop["pending_decision"]["source_proposal_id"] == "EVO-007"
    assert loop["pending_decision"]["telegram_send_state"] == "sent"
    assert len(sent) == 1
    assert len(list(docs.glob("production-v1-run-008-state.json"))) == 1
    assert run["state"] == "WAITING_PRODUCT_DECISION"
    assert run["human_decisions"] == {}
    assert run["authority"]["implementation_write_approved"] is False
    assert run["authority"]["target_repository_write_allowed"] is False
    assert run["authority"]["github_issue_auto_created"] is False
    assert catalog["opportunities"]
    assert catalog["opportunities"][0]["proposal_id"] == "EVO-007"


def test_replenishment_does_not_grant_product_approval(tmp_path):
    docs = tmp_path / "docs"
    _exhausted_loop_docs(docs)
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf")

    continuous_loop_once(
        docs,
        product_repository_path=bookshelf,
        sender=lambda _prompt: {"message_id": "tg-008"},
    )
    run = load_state(docs / "production-v1-run-008-state.json")

    assert "product" not in run["human_decisions"]
    assert run["state"] != "PRODUCT_SELECTED"


def test_rejected_replenished_source_is_not_reminted(tmp_path):
    docs = tmp_path / "docs"
    _exhausted_loop_docs(docs)
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf")
    sent = []

    first = continuous_loop_once(
        docs,
        product_repository_path=bookshelf,
        sender=lambda prompt: sent.append(prompt) or {"message_id": "tg-008"},
    )
    loop = load_loop_state(docs)
    _write_json(
        docs / "m8-telegram-product-decisions-log.json",
        [
            {"decision_id": "DEC-PV1-007-PRODUCT-001", "source_run": "production-v1-20260824-007", "result": "selected"},
            {
                "decision_id": loop["pending_decision"]["decision_id"],
                "source_run": loop["pending_decision"]["run_id"],
                "result": "rejected",
            },
        ],
    )

    rejected = continuous_loop_once(
        docs,
        product_repository_path=bookshelf,
        sender=lambda prompt: sent.append(prompt) or {"message_id": "should-not-send-on-reject"},
    )
    third = continuous_loop_once(
        docs,
        product_repository_path=bookshelf,
        sender=lambda prompt: sent.append(prompt) or {"message_id": "tg-009"},
    )
    loop = load_loop_state(docs)

    assert first["pending_decision"]["source_proposal_id"] == "EVO-007"
    assert rejected["state"] == "IDLE"
    assert third["state"] == "WAITING_PRODUCT_DECISION"
    assert loop["pending_decision"]["run_id"] == "production-v1-20260824-009"
    assert loop["pending_decision"]["source_proposal_id"] == "EVO-008"
    assert loop["pending_decision"]["source_proposal_id"] != "EVO-007"
    assert len(sent) == 2
    assert len(list(docs.glob("production-v1-run-008-state.json"))) == 1
    assert len(list(docs.glob("production-v1-run-009-state.json"))) == 1


def test_dropped_gap_does_not_reuse_source_id(tmp_path):
    bookshelf = write_bookshelf_evidence(tmp_path / "BookShelf", unimplemented=["課金", "DM"], future=[], remaining=[])
    catalog_path = tmp_path / REPLENISHED_CATALOG_FILE
    first = replenish_source_opportunities(repository_path=bookshelf, catalog_path=catalog_path)
    by_text = {item["source_text"]: item["proposal_id"] for item in first["opportunities"]}
    write_bookshelf_evidence(bookshelf, unimplemented=["DM", "フォロー"], future=[], remaining=[])
    second = replenish_source_opportunities(repository_path=bookshelf, catalog_path=catalog_path)
    next_ids = {item["source_text"]: item["proposal_id"] for item in second["opportunities"]}

    assert by_text["課金"] == "EVO-007"
    assert by_text["DM"] == next_ids["DM"] == "EVO-008"
    assert next_ids["フォロー"] == "EVO-009"
    assert "課金" not in next_ids
