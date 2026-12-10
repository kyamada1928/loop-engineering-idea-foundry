import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from scripts.existing_product_evolution import (
    DuplicateRunError,
    FakeAgentAdapter,
    HandoffValidationError,
    RunInputError,
    build_existing_product_handoff,
    build_managed_repository_trial,
    collect_bookshelf_product_input,
    fingerprint_repository_files,
    shape_proposals,
    normalize_product_context,
    rank_candidates,
    run_existing_product_evolution,
)


ROOT = Path(__file__).resolve().parents[1]


def product_payload():
    return {
        "product_id": "PROD-001",
        "product_name": "MapAlbum",
        "short_description": "A mobile app for turning walks into location-based photo albums.",
        "target_users": ["travelers", "parents documenting outings"],
        "current_capabilities": ["GPS photo grouping", "album timeline", "manual captions"],
        "known_limitations": ["album editing is slow", "sharing lacks context"],
        "user_feedback": ["I want an easier way to tell the story of a walk."],
        "constraints": ["keep data local first", "small-team MVP"],
    }


def load_schema(name):
    schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return schema


def validate(schema_name, payload):
    validator = Draft202012Validator(load_schema(schema_name))
    errors = list(validator.iter_errors(payload))
    assert errors == []


def test_valid_existing_product_input_normalizes_context():
    context = normalize_product_context(product_payload())

    assert context["product_id"] == "PROD-001"
    assert context["summary"]["capability_count"] == 3
    assert context["context_sources"] == ["input.current_capabilities", "input.known_limitations", "input.user_feedback"]
    assert context["supplied_evidence"] == {
        "current_capabilities": ["GPS photo grouping", "album timeline", "manual captions"],
        "known_limitations": ["album editing is slow", "sharing lacks context"],
        "user_feedback": ["I want an easier way to tell the story of a walk."],
        "constraints": ["keep data local first", "small-team MVP"],
    }
    assert context["inferences"] == [
        "Improvement surfaces are inferred from known limitations and relevant feedback."
    ]
    assert context["improvement_surfaces"] == ["album editing is slow", "sharing lacks context"]
    validate("existing-product.schema.json", product_payload())


def test_invalid_input_rejected():
    payload = product_payload()
    payload["current_capabilities"] = []

    with pytest.raises(RunInputError, match="current_capabilities"):
        normalize_product_context(payload)


def test_empty_opportunity_output_fails_closed(tmp_path):
    adapter = FakeAgentAdapter(opportunities=[])

    result = run_existing_product_evolution(tmp_path / "runs", "m4-empty", product_payload(), adapter=adapter)

    assert result["summary"]["status"] == "FAILED_CONTROLLED"
    assert result["completion_result"]["failure_reason"] == "No usable improvement opportunities were generated."
    assert result["completion_result"]["final_candidate_count"] == 0


def test_duplicate_run_id_rejected(tmp_path):
    run_root = tmp_path / "runs"
    run_existing_product_evolution(run_root, "m4-duplicate", product_payload(), adapter=FakeAgentAdapter())

    with pytest.raises(DuplicateRunError, match="m4-duplicate"):
        run_existing_product_evolution(run_root, "m4-duplicate", product_payload(), adapter=FakeAgentAdapter())


def test_output_schema_validation_for_final_candidates(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-schema", product_payload(), adapter=FakeAgentAdapter())

    assert result["final_candidates"][0]["priority_signal"]["signals"] == {
        "user_value": 9,
        "problem_importance": 9,
        "implementation_scope": 8,
        "dependency_risk": 7,
        "evidence_strength": 9,
    }
    validate("evolution-proposal.schema.json", result["final_candidates"][0])


def test_fake_agent_execution_is_deterministic(tmp_path):
    first = run_existing_product_evolution(tmp_path / "a", "m4-deterministic", product_payload(), adapter=FakeAgentAdapter())
    second = run_existing_product_evolution(tmp_path / "b", "m4-deterministic", product_payload(), adapter=FakeAgentAdapter())

    assert first["final_candidates"] == second["final_candidates"]
    assert first["opportunities"] == second["opportunities"]


def test_ranked_final_candidate_generation_orders_priority():
    context = normalize_product_context(product_payload())
    opportunities = [
        {
            "opportunity_id": "OPP-001",
            "problem": "lower priority",
            "target_user": "travelers",
            "rationale": "Useful but less urgent.",
            "source_context": ["known_limitations[1]"],
            "priority_signal": {"score": 6, "reason": "medium"},
        },
        {
            "opportunity_id": "OPP-002",
            "problem": "higher priority",
            "target_user": "travelers",
            "rationale": "Directly blocks completion.",
            "source_context": ["known_limitations[0]"],
            "priority_signal": {"score": 9, "reason": "high"},
        },
    ]
    candidates = shape_proposals(opportunities, context)

    ranked = rank_candidates(candidates)

    assert [item["rank"] for item in ranked] == [1, 2]
    assert [item["proposal_id"] for item in ranked] == ["EVO-002", "EVO-001"]


def test_partial_agent_failure_behavior(tmp_path):
    adapter = FakeAgentAdapter(fail_shape=True)

    result = run_existing_product_evolution(tmp_path / "runs", "m4-partial", product_payload(), adapter=adapter)

    assert result["summary"]["status"] == "FAILED_CONTROLLED"
    assert result["summary"]["agent_execution_status"]["improvement_scout"] == "failed"
    assert not (Path(result["run_path"]) / "03_FINAL_EVOLUTION_CANDIDATES.json").exists()


def test_valid_existing_project_handoff_preserves_traceability(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-handoff", product_payload(), adapter=FakeAgentAdapter())

    handoff = build_existing_product_handoff(
        result["run_path"],
        proposal_id="EVO-001",
        repository="kyamada1928/mapalbum",
        work_item_id="WORK-050",
        acceptance_criteria=["Album cleanup can be completed in a guided flow."],
        out_of_scope=["Automatic GitHub Issue creation"],
        implementation_notes="Human selected this proposal after M4-1 review.",
    )

    assert handoff["validation_result"]["status"] == "valid"
    assert handoff["selected_proposal"]["proposal_id"] == "EVO-001"
    request = handoff["handoff_request"]
    assert request["request_type"] == "existing-project"
    assert request["source_system"] == "idea-foundry"
    assert request["work_item_id"] == "WORK-050"
    assert request["product_id"] == "PROD-001"
    assert request["repository"] == "kyamada1928/mapalbum"
    assert request["source_run"] == "m4-handoff"
    assert request["proposal_id"] == "EVO-001"
    assert request["title"] == "Improve MapAlbum: album editing is slow"
    assert request["objective"] == "Create a guided edit flow for the slowest album-cleanup step."
    assert request["acceptance_criteria"] == ["Album cleanup can be completed in a guided flow."]
    assert request["out_of_scope"] == ["Automatic GitHub Issue creation"]
    assert request["risks"] == ["workflow may be too narrow"]
    assert request["dependencies"] == ["existing album timeline"]
    assert request["implementation_notes"] == "Human selected this proposal after M4-1 review."
    assert request["traceability"] == {
        "source_system": "idea-foundry",
        "source_run": "m4-handoff",
        "proposal_id": "EVO-001",
        "proposal_rank": 1,
        "source_artifacts": [
            "INPUT_EXISTING_PRODUCT.json",
            "01_NORMALIZED_PRODUCT_CONTEXT.json",
            "03_FINAL_EVOLUTION_CANDIDATES.json",
        ],
    }
    validate("existing-product-handoff.schema.json", request)


def test_invalid_handoff_proposal_id_rejected(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-missing-proposal", product_payload(), adapter=FakeAgentAdapter())

    with pytest.raises(HandoffValidationError, match="selected proposal does not exist"):
        build_existing_product_handoff(
            result["run_path"],
            proposal_id="EVO-999",
            repository="kyamada1928/mapalbum",
            work_item_id="WORK-050",
            acceptance_criteria=["The selected change works."],
            out_of_scope=["Telegram approval"],
        )


def test_missing_source_run_rejected(tmp_path):
    with pytest.raises(HandoffValidationError, match="source run does not exist"):
        build_existing_product_handoff(
            tmp_path / "runs" / "missing",
            proposal_id="EVO-001",
            repository="kyamada1928/mapalbum",
            work_item_id="WORK-050",
            acceptance_criteria=["The selected change works."],
            out_of_scope=["Telegram approval"],
        )


def test_missing_repository_rejected(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-no-repo", product_payload(), adapter=FakeAgentAdapter())

    with pytest.raises(HandoffValidationError, match="required target repository identity is missing"):
        build_existing_product_handoff(
            result["run_path"],
            proposal_id="EVO-001",
            repository="",
            work_item_id="WORK-050",
            acceptance_criteria=["The selected change works."],
            out_of_scope=["Telegram approval"],
        )


def test_empty_handoff_acceptance_criteria_rejected(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-empty-ac", product_payload(), adapter=FakeAgentAdapter())

    with pytest.raises(HandoffValidationError, match="acceptance criteria are empty"):
        build_existing_product_handoff(
            result["run_path"],
            proposal_id="EVO-001",
            repository="kyamada1928/mapalbum",
            work_item_id="WORK-050",
            acceptance_criteria=[],
            out_of_scope=["Telegram approval"],
        )


def test_handoff_request_type_must_be_existing_project(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-bad-type", product_payload(), adapter=FakeAgentAdapter())

    with pytest.raises(HandoffValidationError, match="request_type is invalid"):
        build_existing_product_handoff(
            result["run_path"],
            proposal_id="EVO-001",
            repository="kyamada1928/mapalbum",
            work_item_id="WORK-050",
            acceptance_criteria=["The selected change works."],
            out_of_scope=["Telegram approval"],
            request_type="new-product",
        )


def test_handoff_rejects_malformed_boundary_metadata(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-bad-trace", product_payload(), adapter=FakeAgentAdapter())

    with pytest.raises(HandoffValidationError, match="protected boundary metadata is malformed"):
        build_existing_product_handoff(
            result["run_path"],
            proposal_id="EVO-001",
            repository="kyamada1928/mapalbum",
            work_item_id="WORK-050",
            acceptance_criteria=["The selected change works."],
            out_of_scope=["Telegram approval"],
            traceability={"source_system": "koki-agent-kit"},
        )


def test_handoff_output_is_deterministic(tmp_path):
    first_run = run_existing_product_evolution(tmp_path / "a", "m4-deterministic-handoff", product_payload(), adapter=FakeAgentAdapter())
    second_run = run_existing_product_evolution(tmp_path / "b", "m4-deterministic-handoff", product_payload(), adapter=FakeAgentAdapter())

    kwargs = {
        "proposal_id": "EVO-001",
        "repository": "kyamada1928/mapalbum",
        "work_item_id": "WORK-050",
        "acceptance_criteria": ["The selected change works."],
        "out_of_scope": ["Telegram approval"],
    }

    assert build_existing_product_handoff(first_run["run_path"], **kwargs) == build_existing_product_handoff(
        second_run["run_path"], **kwargs
    )


def test_m4_1_behavior_unchanged_after_handoff_addition(tmp_path):
    result = run_existing_product_evolution(tmp_path / "runs", "m4-unchanged", product_payload(), adapter=FakeAgentAdapter())

    assert result["completion_result"]["status"] == "READY_FOR_HUMAN_REVIEW"
    assert [item["proposal_id"] for item in result["final_candidates"]] == ["EVO-001", "EVO-002"]
    assert result["summary"]["recommended_next_action"] == "Human review of ranked evolution candidates, then M4-2 handoff design."


def make_bookshelf_repo(tmp_path):
    repo = tmp_path / "BookShelf"
    (repo / "TonariNoHondana" / "Services").mkdir(parents=True)
    (repo / "supabase").mkdir()
    (repo / "README.md").write_text(
        """# となりの本棚

「となりの本棚」は、運営提供のお題に沿って作った小さな3冊本棚が、ランダムに他のユーザーへ流れていくiOSアプリです。

## 技術スタック

- iOS 17+
- SwiftUI
- Supabase Auth / Postgres / RLS
- Google Books API

## 実装済みMVP

- 初回オンボーディング
- ホームで公開本棚をランダム表示
- 本棚作成
- Google Books API検索
- 手動本登録
- 本の「あとで読む」保存/解除
- 本棚保存/解除
- 閲覧履歴 `viewed/skipped/saved`
- 本棚非表示
- 本棚通報
- 保存画面
- マイ本棚一覧
- Supabase未設定時のクラッシュ回避

## 未実装

- 5冊本棚のUI完全対応
- Sign in with Apple完全対応
- openBDによるISBN補完の本実装
- 既存本棚の編集画面

## 今後の拡張予定

- `shelves.random_key` を追加し、ランダム本棚取得をDB効率のよい方式へ変更
- 管理者向け通報レビュー画面
""",
        encoding="utf-8",
    )
    (repo / "Package.swift").write_text(
        'let package = Package(name: "TonariNoHondana")\n',
        encoding="utf-8",
    )
    (repo / "supabase" / "schema.sql").write_text(
        "create table reports (id uuid primary key);\n",
        encoding="utf-8",
    )
    (repo / "TonariNoHondana" / "Services" / "ShelfService.swift").write_text(
        "func fetchRandomShelf() {}\nfunc saveShelfDraft() {}\n",
        encoding="utf-8",
    )
    return repo


def test_managed_repository_context_is_read_only_and_product_definition_validates(tmp_path):
    repo = make_bookshelf_repo(tmp_path)
    before = fingerprint_repository_files(repo)

    product = collect_bookshelf_product_input(repo)

    assert fingerprint_repository_files(repo) == before
    assert product["product_id"] == "bookshelf"
    assert product["product_name"] == "BookShelf"
    assert product["target_users"] == ["unknown: target users are not explicitly identified in repository evidence"]
    assert "Google Books API search" in product["current_capabilities"]
    assert "5-book shelf UI is not fully supported" in product["known_limitations"]
    assert "No fabricated user feedback; repository evidence does not include direct user feedback." in product["constraints"]
    validate("existing-product.schema.json", product)


def test_managed_trial_artifacts_and_handoff_validate_without_target_mutation(tmp_path):
    repo = make_bookshelf_repo(tmp_path)
    output_root = tmp_path / "trial"

    trial = build_managed_repository_trial(repo, output_root=output_root)

    assert trial["classification"] == "M4_MANAGED_TRIAL_PASS"
    assert trial["preflight"]["target_repository_mutation_before"] == "not_detected_by_file_fingerprint"
    assert trial["postflight"]["target_repository_mutation_after"] == "not_detected_by_file_fingerprint"
    assert trial["product_input"]["user_feedback"] == [
        "unknown: repository evidence does not contain direct user feedback"
    ]
    assert trial["evolution_result"]["proposal_count"] == 6
    assert [item["proposal_id"] for item in trial["quality_review_packet"]] == [
        "EVO-001",
        "EVO-002",
        "EVO-003",
        "EVO-004",
        "EVO-005",
        "EVO-006",
    ]
    assert trial["quality_review_packet"][0]["proposal_id"] == "EVO-001"
    assert trial["handoff_dry_run"]["handoff_request"]["request_type"] == "existing-project"
    assert trial["handoff_dry_run"]["handoff_request"]["repository"] == "kyamada1928/BookShelf"
    assert trial["handoff_dry_run"]["validation_result"]["status"] == "valid"
    assert (output_root / "bookShelf-m4-managed-trial.json").exists()
    validate("existing-product-handoff.schema.json", trial["handoff_dry_run"]["handoff_request"])


def test_target_repository_mutation_is_prohibited_during_trial(tmp_path):
    repo = make_bookshelf_repo(tmp_path)
    before = fingerprint_repository_files(repo)
    (repo / "README.md").write_text("changed outside trial\n", encoding="utf-8")

    with pytest.raises(RunInputError, match="target repository changed before trial start"):
        build_managed_repository_trial(repo, output_root=tmp_path / "trial", expected_fingerprint=before)


def test_malformed_managed_repository_identity_fails_closed(tmp_path):
    repo = make_bookshelf_repo(tmp_path)

    with pytest.raises(HandoffValidationError, match="existing-product-handoff.schema.json validation failed"):
        build_managed_repository_trial(repo, output_root=tmp_path / "trial", repository_identity="bad repo identity")
