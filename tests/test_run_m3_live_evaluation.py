import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from scripts import new_product_poc
from scripts import run_m3_live_pilot as pilot
from scripts import run_m3_live_evaluation as final_runner
from tests.test_run_m3_live_pilot import EmptyPipelineAdapter, StubBaselineAdapter, StubPipelineAdapter


ROOT = Path(__file__).resolve().parents[1]
THEMES = ROOT / "tests" / "fixtures" / "m3-live-agent-evaluation" / "themes.json"
SCHEMA = ROOT / "schemas" / "m3-evaluation-run.schema.json"
FIXED_THEME_IDS = (
    "familiar-consumer-friction",
    "physical-device-capability",
    "awkward-social-behavior",
)
FINAL_RUN_ID = "m3-final-2026-08-13-001"


def _config(tmp_path, **overrides):
    values = dict(
        m3_run_id=FINAL_RUN_ID,
        evaluation_stage="final",
        codex_cli="python",
        output_root=tmp_path,
        timeout_seconds=30,
    )
    values.update(overrides)
    return final_runner.EvaluationConfig(**values)


def test_final_requires_exactly_three_fixed_themes():
    themes = final_runner.load_fixed_themes(THEMES)

    assert [theme["theme_id"] for theme in themes] == list(FIXED_THEME_IDS)
    with pytest.raises(final_runner.EvaluationRunnerError, match="exactly 3"):
        final_runner.validate_final_theme_ids(FIXED_THEME_IDS[:2])


def test_final_theme_order_matches_fixture():
    assert tuple(theme["theme_id"] for theme in final_runner.load_fixed_themes(THEMES)) == FIXED_THEME_IDS
    final_runner.validate_final_theme_ids(FIXED_THEME_IDS)


def test_final_rejects_theme_omission():
    with pytest.raises(final_runner.EvaluationRunnerError, match="omit|exactly 3|fixture"):
        final_runner.validate_final_theme_ids(
            ("familiar-consumer-friction", "physical-device-capability")
        )


def test_final_rejects_theme_reorder():
    with pytest.raises(final_runner.EvaluationRunnerError, match="order|fixture"):
        final_runner.validate_final_theme_ids(
            (
                "familiar-consumer-friction",
                "awkward-social-behavior",
                "physical-device-capability",
            )
        )


def test_pilot_runner_still_rejects_final_stage_and_keeps_one_theme_contract(tmp_path):
    with pytest.raises(pilot.PilotRunnerError, match="one-theme pilot"):
        pilot.preflight(
            pilot.PilotConfig(
                m3_run_id="m3-pilot-2026-08-03-008",
                evaluation_stage="final",
                theme_id="familiar-consumer-friction",
                codex_cli="python",
                output_root=tmp_path,
                timeout_seconds=30,
            )
        )


def test_run_evaluation_writes_schema_valid_three_theme_comparison(tmp_path):
    report = final_runner.run_evaluation(
        _config(tmp_path),
        baseline_adapter=StubBaselineAdapter(),
        pipeline_adapter=StubPipelineAdapter(),
        preflight_checks=False,
    )
    comparison = json.loads(
        (tmp_path / "docs" / "m3-evaluation" / f"{FINAL_RUN_ID}-comparison.json").read_text(encoding="utf-8")
    )
    summary = (tmp_path / "docs" / "m3-evaluation" / f"{FINAL_RUN_ID}-summary.md").read_text(encoding="utf-8")

    assert report["evaluation_stage"] == "final"
    assert report["schema_validation_result"] == "passed"
    assert comparison["evaluation_stage"] == "final"
    assert [theme["theme_id"] for theme in comparison["themes"]] == list(FIXED_THEME_IDS)
    assert comparison["go_no_go"]["decision"] == "NO-GO"
    assert comparison["go_no_go"]["multi_agent_theme_wins"] == 0
    assert "m3-final-2026-08-13-001" in summary
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert list(Draft202012Validator(schema).iter_errors(comparison)) == []


def test_calculate_go_no_go_requires_two_wins_prototype_cost_and_stability():
    themes = [
        {"winner": "multi_agent", "prototype_candidate_ids": ["IDEA-2026-001"]},
        {"winner": "multi_agent", "prototype_candidate_ids": []},
        {"winner": "tie", "prototype_candidate_ids": []},
    ]

    result = final_runner.calculate_go_no_go(themes, cost_acceptable=True, stability_acceptable=True)

    assert result["decision"] == "GO"
    assert result["multi_agent_theme_wins"] == 2
    assert result["prototype_candidate_count"] == 1
    assert result["cost_acceptable"] is True
    assert result["stability_acceptable"] is True


def test_calculate_go_no_go_is_fail_closed_without_human_superiority():
    themes = [
        {"winner": "tie", "prototype_candidate_ids": ["IDEA-2026-001"]},
        {"winner": "tie", "prototype_candidate_ids": ["IDEA-2026-002"]},
        {"winner": "tie", "prototype_candidate_ids": []},
    ]

    result = final_runner.calculate_go_no_go(themes, cost_acceptable=False, stability_acceptable=True)

    assert result["decision"] == "NO-GO"
    assert result["multi_agent_theme_wins"] == 0
    assert "Human quality scores were not fabricated" in result["reason"]


def test_one_theme_controlled_failure_is_recorded_fail_closed(tmp_path):
    adapters = {
        "familiar-consumer-friction": StubPipelineAdapter(),
        "physical-device-capability": EmptyPipelineAdapter(),
        "awkward-social-behavior": StubPipelineAdapter(),
    }

    report = final_runner.run_evaluation(
        _config(tmp_path),
        baseline_adapter=StubBaselineAdapter(),
        pipeline_adapters=adapters,
        preflight_checks=False,
    )
    comparison = json.loads(
        (tmp_path / "docs" / "m3-evaluation" / f"{FINAL_RUN_ID}-comparison.json").read_text(encoding="utf-8")
    )

    assert [theme["theme_id"] for theme in comparison["themes"]] == list(FIXED_THEME_IDS)
    assert report["theme_status"]["physical-device-capability"]["multi_agent_status"] == "failed"
    assert report["theme_status"]["familiar-consumer-friction"]["multi_agent_status"] == "passed"
    assert report["theme_status"]["awkward-social-behavior"]["multi_agent_status"] == "passed"
    assert comparison["go_no_go"]["stability_acceptable"] is False
    assert comparison["go_no_go"]["decision"] == "NO-GO"
    assert report["schema_validation_result"] == "passed"


def test_preflight_rejects_duplicate_final_run_id(tmp_path):
    duplicate_id = "m3-final-2026-08-14-009"
    (tmp_path / "runs" / duplicate_id).mkdir(parents=True)

    with pytest.raises(final_runner.EvaluationRunnerError, match="already exists"):
        final_runner.preflight(_config(tmp_path, m3_run_id=duplicate_id))


def test_preflight_protects_historical_pilot_artifacts(tmp_path):
    for run_id in (
        "m3-pilot-2026-08-03-001",
        "m3-pilot-2026-08-03-006",
        "m3-pilot-2026-08-03-007",
        "m3-final-2026-08-13-001",
    ):
        with pytest.raises(final_runner.EvaluationRunnerError, match="historical"):
            final_runner.preflight(_config(tmp_path, m3_run_id=run_id))


def test_live_final_runner_defaults_to_codex_cli_adapter_not_fake(tmp_path):
    baseline, pipeline = final_runner.make_live_adapters(_config(tmp_path))

    assert isinstance(pipeline, new_product_poc.CodexCliAgentAdapter)
    assert not isinstance(pipeline, new_product_poc.FakeAgentAdapter)
    assert isinstance(baseline, pilot.BaselineCodexAdapter)


def test_final_runner_has_no_openai_api_key_dependency():
    sources = [
        Path(final_runner.__file__).read_text(encoding="utf-8"),
        Path(pilot.__file__).read_text(encoding="utf-8"),
        Path(ROOT / "scripts" / "m3_live_common.py").read_text(encoding="utf-8"),
    ]

    assert all("OPENAI_API_KEY" not in source for source in sources)


def test_cli_requires_final_stage_and_rejects_theme_subset():
    with pytest.raises(SystemExit):
        final_runner.parse_args(
            [
                "--m3-run-id",
                FINAL_RUN_ID,
                "--evaluation-stage",
                "pilot",
                "--codex-cli",
                "codex",
                "--output-root",
                ".",
            ]
        )
    with pytest.raises(SystemExit):
        final_runner.parse_args(
            [
                "--m3-run-id",
                FINAL_RUN_ID,
                "--evaluation-stage",
                "final",
                "--theme-id",
                "familiar-consumer-friction",
                "--codex-cli",
                "codex",
                "--output-root",
                ".",
            ]
        )


def test_pilot_historical_protection_includes_007(tmp_path):
    with pytest.raises(pilot.PilotRunnerError, match="historical run must not be overwritten"):
        pilot.preflight(
            pilot.PilotConfig(
                m3_run_id="m3-pilot-2026-08-03-007",
                evaluation_stage="pilot",
                theme_id="familiar-consumer-friction",
                codex_cli="python",
                output_root=tmp_path,
                timeout_seconds=30,
            )
        )
