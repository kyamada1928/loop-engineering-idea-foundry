import inspect
import json
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator

from scripts import m3_live_common as common
from scripts import run_m3_live_evaluation as final_runner
from tests.test_run_m3_live_pilot import StubBaselineAdapter, StubPipelineAdapter


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schemas" / "m3-evaluation-run.schema.json"
FINAL_COMPARISON = ROOT / "docs" / "m3-evaluation" / "m3-final-2026-08-13-001-comparison.json"
HISTORICAL_COMPARISONS = (
    ROOT / "docs" / "m3-evaluation" / "m3-pilot-2026-08-03-001-comparison.json",
    ROOT / "docs" / "m3-evaluation" / "m3-pilot-2026-08-03-007-comparison.json",
    FINAL_COMPARISON,
)
HUMAN_AXES = (
    "novelty",
    "surprise",
    "build_interest",
    "usefulness",
    "agent_diversity",
)
APPROVED_HUMAN_SCORES = {
    "familiar-consumer-friction": {
        "baseline": {
            "novelty": 7,
            "surprise": 6,
            "build_interest": 7,
            "usefulness": 8,
            "agent_diversity": 7,
        },
        "multi_agent": {
            "novelty": 8,
            "surprise": 8,
            "build_interest": 8,
            "usefulness": 7,
            "agent_diversity": 7,
        },
        "winner": "multi_agent",
        "prototype_candidate_ids": ["IDEA-2026-003"],
    },
    "physical-device-capability": {
        "baseline": {
            "novelty": 7,
            "surprise": 6,
            "build_interest": 7,
            "usefulness": 8,
            "agent_diversity": 6,
        },
        "multi_agent": {
            "novelty": 9,
            "surprise": 9,
            "build_interest": 9,
            "usefulness": 8,
            "agent_diversity": 8,
        },
        "winner": "multi_agent",
        "prototype_candidate_ids": ["IDEA-2026-004"],
    },
    "awkward-social-behavior": {
        "baseline": {
            "novelty": 7,
            "surprise": 7,
            "build_interest": 7,
            "usefulness": 8,
            "agent_diversity": 7,
        },
        "multi_agent": {
            "novelty": 9,
            "surprise": 9,
            "build_interest": 8,
            "usefulness": 7,
            "agent_diversity": 8,
        },
        "winner": "multi_agent",
        "prototype_candidate_ids": ["IDEA-2026-004"],
    },
}
FINAL_001_COST_RECORD = {
    "total_tokens": 252466,
    "input_tokens": 213494,
    "cached_input_tokens": 158336,
    "output_tokens": 38972,
    "reasoning_output_tokens": 349,
    "live_invocation_count": 15,
    "threshold_total_tokens": 300000,
    "usage_based_api_billing": False,
    "provenance": "recovered post-run from all 15 Codex session completion records",
    "policy_adopted_after_run": True,
}


def _schema_errors(record):
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return list(Draft202012Validator(schema).iter_errors(record))


def test_cost_pass_below_token_threshold():
    assert common.evaluate_cost_acceptable(total_tokens=299999, usage_based_api_billing=False) is True


def test_cost_pass_equal_token_threshold():
    assert common.evaluate_cost_acceptable(total_tokens=300000, usage_based_api_billing=False) is True


def test_cost_fail_above_token_threshold():
    assert common.evaluate_cost_acceptable(total_tokens=300001, usage_based_api_billing=False) is False


def test_cost_fail_closed_when_usage_missing():
    assert common.evaluate_cost_acceptable(total_tokens=None, usage_based_api_billing=False) is False


def test_cost_fail_when_usage_based_api_billing_used():
    assert common.evaluate_cost_acceptable(total_tokens=1000, usage_based_api_billing=True) is False


def test_final_go_requires_quality_stability_and_cost():
    themes = [
        {"winner": "multi_agent", "prototype_candidate_ids": ["IDEA-2026-001"]},
        {"winner": "multi_agent", "prototype_candidate_ids": ["IDEA-2026-002"]},
        {"winner": "tie", "prototype_candidate_ids": []},
    ]

    missing_cost = common.calculate_go_no_go(themes, cost_acceptable=False, stability_acceptable=True)
    missing_stability = common.calculate_go_no_go(themes, cost_acceptable=True, stability_acceptable=False)
    missing_quality = common.calculate_go_no_go(
        [
            {"winner": "tie", "prototype_candidate_ids": ["IDEA-2026-001"]},
            {"winner": "tie", "prototype_candidate_ids": []},
            {"winner": "tie", "prototype_candidate_ids": []},
        ],
        cost_acceptable=True,
        stability_acceptable=True,
    )
    complete = common.calculate_go_no_go(themes, cost_acceptable=True, stability_acceptable=True)

    assert missing_cost["decision"] == "NO-GO"
    assert missing_stability["decision"] == "NO-GO"
    assert missing_quality["decision"] == "NO-GO"
    assert complete["decision"] == "GO"


def test_historical_evaluation_artifacts_remain_schema_valid():
    for path in HISTORICAL_COMPARISONS:
        record = json.loads(path.read_text(encoding="utf-8"))
        assert _schema_errors(record) == [], path.name


def test_final_001_human_scores_remain_unchanged():
    record = json.loads(FINAL_COMPARISON.read_text(encoding="utf-8"))
    for theme in record["themes"]:
        expected = APPROVED_HUMAN_SCORES[theme["theme_id"]]
        for axis in HUMAN_AXES:
            assert theme["scores"][axis]["baseline"] == expected["baseline"][axis]
            assert theme["scores"][axis]["multi_agent"] == expected["multi_agent"][axis]
        assert theme["winner"] == expected["winner"]
        assert theme["prototype_candidate_ids"] == expected["prototype_candidate_ids"]


def test_final_001_recalculation_does_not_require_live_codex():
    source = inspect.getsource(common.apply_cost_policy_to_comparison)
    assert "run_evaluation" not in source
    assert "CodexCliAgentAdapter" not in source
    assert "subprocess" not in source

    original = json.loads(FINAL_COMPARISON.read_text(encoding="utf-8"))
    scores_before = deepcopy([theme["scores"] for theme in original["themes"]])
    updated = common.apply_cost_policy_to_comparison(original, FINAL_001_COST_RECORD)

    assert updated["go_no_go"]["decision"] == "GO"
    assert [theme["scores"] for theme in updated["themes"]] == scores_before
    assert updated["cost_record"]["total_tokens"] == 252466
    assert updated["cost_record"]["policy_adopted_after_run"] is True


def test_final_001_promoted_result_is_go_under_adopted_cost_policy():
    record = json.loads(FINAL_COMPARISON.read_text(encoding="utf-8"))
    go = record["go_no_go"]
    cost = record["cost_record"]

    assert record["run_id"] == "m3-final-2026-08-13-001"
    assert go["decision"] == "GO"
    assert go["multi_agent_theme_wins"] == 3
    assert go["prototype_candidate_count"] >= 1
    assert go["stability_acceptable"] is True
    assert go["cost_acceptable"] is True
    assert cost["total_tokens"] == 252466
    assert cost["threshold_total_tokens"] == 300000
    assert cost["usage_based_api_billing"] is False
    assert cost["policy_adopted_after_run"] is True
    assert "252466" in go["reason"]
    assert "300000" in go["reason"]
    assert "after run" in go["reason"].lower()
    assert "quality" in go["reason"].lower()
    assert "stability" in go["reason"].lower()
    assert _schema_errors(record) == []


def test_final_runner_fail_closed_without_recorded_usage(tmp_path):
    report = final_runner.run_evaluation(
        final_runner.EvaluationConfig(
            m3_run_id="m3-final-2026-08-14-001",
            evaluation_stage="final",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=StubBaselineAdapter(),
        pipeline_adapter=StubPipelineAdapter(),
        preflight_checks=False,
    )

    assert report["codex_usage"] is None
    assert report["go_no_go"]["cost_acceptable"] is False
    assert report["go_no_go"]["decision"] == "NO-GO"


def test_final_runner_accepts_usage_at_threshold(tmp_path):
    adapter = StubBaselineAdapter()
    adapter.codex_usage = {"total_tokens": 300000, "usage_based_api_billing": False}

    report = final_runner.run_evaluation(
        final_runner.EvaluationConfig(
            m3_run_id="m3-final-2026-08-14-002",
            evaluation_stage="final",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=adapter,
        pipeline_adapter=StubPipelineAdapter(),
        preflight_checks=False,
    )

    assert report["go_no_go"]["cost_acceptable"] is True


def test_final_runner_rejects_usage_based_api_billing(tmp_path):
    adapter = StubBaselineAdapter()
    adapter.codex_usage = {"total_tokens": 1000, "usage_based_api_billing": True}

    report = final_runner.run_evaluation(
        final_runner.EvaluationConfig(
            m3_run_id="m3-final-2026-08-14-003",
            evaluation_stage="final",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=adapter,
        pipeline_adapter=StubPipelineAdapter(),
        preflight_checks=False,
    )

    assert report["go_no_go"]["cost_acceptable"] is False
    assert report["go_no_go"]["decision"] == "NO-GO"


def test_cost_policy_source_does_not_introduce_openai_api_key():
    sources = [
        Path(common.__file__).read_text(encoding="utf-8"),
        Path(final_runner.__file__).read_text(encoding="utf-8"),
    ]
    assert all("OPENAI_API_KEY" not in source for source in sources)
