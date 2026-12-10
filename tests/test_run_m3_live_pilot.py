import json
import subprocess
from pathlib import Path

import pytest

from scripts import new_product_poc
from scripts import run_m3_live_pilot as runner


ROOT = Path(__file__).resolve().parents[1]
THEMES = ROOT / "tests" / "fixtures" / "m3-live-agent-evaluation" / "themes.json"
SCHEMA = ROOT / "schemas" / "m3-evaluation-run.schema.json"


def _idea(prefix, source_agent, index):
    return {
        "id": f"{prefix}-{index:02d}",
        "title": f"{source_agent} idea {index}",
        "one_line": f"A concrete package pickup concept {index}.",
        "source_agent": source_agent,
        "core_experience": "A renter sees the right pickup moment.",
        "target_user": "Urban apartment renters",
        "target_moment": "when a package or return is waiting",
        "novel_element": f"timing mechanism {index}",
        "required_capabilities": ["notifications"],
        "risks": ["building context may be incomplete"],
        "final_candidate_allowed": True,
    }


class StubBaselineAdapter:
    version = "codex-cli 0.146.0"

    def __init__(self, output=None, exc=None):
        self.output = output if output is not None else [_idea("H", "heretic", 1)]
        self.exc = exc
        self.calls = []

    def run_baseline(self, theme, timeout_seconds):
        self.calls.append((theme, timeout_seconds))
        if self.exc:
            raise self.exc
        return self.output


class StubPipelineAdapter(new_product_poc.FakeAgentAdapter):
    def __init__(self, *args, exc=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.exc = exc

    def generate_ideas(self, agent, brief, feedback=None):
        if self.exc:
            raise self.exc
        return super().generate_ideas(agent, brief, feedback=feedback)


class EmptyPipelineAdapter(new_product_poc.FakeAgentAdapter):
    def generate_ideas(self, agent, brief, feedback=None):
        self.calls[agent] = self.calls.get(agent, 0) + 1
        return []


def test_load_selected_theme_accepts_valid_fixed_theme():
    theme = runner.load_selected_theme(THEMES, "familiar-consumer-friction")

    assert theme["theme_id"] == "familiar-consumer-friction"
    assert theme["theme"]
    assert theme["normal_prompt_baseline"]


def test_load_selected_theme_rejects_invalid_theme():
    with pytest.raises(runner.PilotRunnerError, match="theme not found"):
        runner.load_selected_theme(THEMES, "missing-theme")


def test_preflight_rejects_historical_run_ids(tmp_path):
    with pytest.raises(runner.PilotRunnerError, match="historical run must not be overwritten"):
        runner.preflight(
            runner.PilotConfig(
                m3_run_id="m3-pilot-2026-08-03-005",
                evaluation_stage="pilot",
                theme_id="familiar-consumer-friction",
                codex_cli="python",
                output_root=tmp_path,
                timeout_seconds=30,
            )
        )


def test_preflight_rejects_duplicate_m3_run_id(tmp_path):
    (tmp_path / "runs" / "m3-pilot-2026-08-03-002").mkdir(parents=True)

    with pytest.raises(runner.PilotRunnerError, match="already exists"):
        runner.preflight(
            runner.PilotConfig(
                m3_run_id="m3-pilot-2026-08-03-002",
                evaluation_stage="pilot",
                theme_id="familiar-consumer-friction",
                codex_cli="python",
                output_root=tmp_path,
                timeout_seconds=30,
            )
        )


def test_preflight_rejects_existing_summary_or_comparison(tmp_path):
    output_dir = tmp_path / "docs" / "m3-evaluation"
    output_dir.mkdir(parents=True)
    (output_dir / "m3-pilot-2026-08-03-002-summary.md").write_text("exists", encoding="utf-8")

    with pytest.raises(runner.PilotRunnerError, match="already exists"):
        runner.preflight(
            runner.PilotConfig(
                m3_run_id="m3-pilot-2026-08-03-002",
                evaluation_stage="pilot",
                theme_id="familiar-consumer-friction",
                codex_cli="python",
                output_root=tmp_path,
                timeout_seconds=30,
            )
        )


def test_run_pilot_executes_baseline_and_multi_agent_with_matching_inputs(tmp_path):
    baseline = StubBaselineAdapter()
    pipeline = StubPipelineAdapter()

    report = runner.run_pilot(
        runner.PilotConfig(
            m3_run_id="m3-pilot-2026-08-03-002",
            evaluation_stage="pilot",
            theme_id="familiar-consumer-friction",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=baseline,
        pipeline_adapter=pipeline,
        preflight_checks=False,
    )

    assert len(baseline.calls) == 1
    baseline_theme = baseline.calls[0][0]
    assert baseline_theme["theme"] == runner.load_selected_theme(THEMES, "familiar-consumer-friction")["theme"]
    assert baseline_theme["input_conditions"]["same_forbidden_patterns"]
    assert set(pipeline.calls) == set(new_product_poc.IDEATION_AGENTS)
    assert report["selected_theme_id"] == "familiar-consumer-friction"
    assert report["baseline_status"] == "passed"
    assert report["multi_agent_status"] == "passed"
    assert report["initial_idea_count"] == 48
    assert report["final_productized_count"] > 0


def test_run_pilot_generates_one_theme_comparison_and_summary(tmp_path):
    report = runner.run_pilot(
        runner.PilotConfig(
            m3_run_id="m3-pilot-2026-08-03-002",
            evaluation_stage="pilot",
            theme_id="familiar-consumer-friction",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=StubBaselineAdapter(),
        pipeline_adapter=StubPipelineAdapter(),
        preflight_checks=False,
    )

    comparison_path = tmp_path / "docs" / "m3-evaluation" / "m3-pilot-2026-08-03-002-comparison.json"
    summary_path = tmp_path / "docs" / "m3-evaluation" / "m3-pilot-2026-08-03-002-summary.md"
    comparison = json.loads(comparison_path.read_text(encoding="utf-8"))

    assert report["schema_validation_result"] == "passed"
    assert comparison["evaluation_stage"] == "pilot"
    assert [theme["theme_id"] for theme in comparison["themes"]] == ["familiar-consumer-friction"]
    assert comparison["go_no_go"]["decision"] == "NO-GO"
    assert "not the final" in comparison["go_no_go"]["reason"].lower()
    summary = summary_path.read_text(encoding="utf-8")
    assert "m3-pilot-2026-08-03-002" in summary
    assert "Final M3 Go / No-Go: not claimed" in summary


def test_run_pilot_records_partial_agent_failure_retry_timeout_and_sanitized_output(tmp_path):
    pipeline = StubPipelineAdapter(fail_first_agents={"cross-domain"}, reject_first_review=True)
    baseline_error = subprocess.TimeoutExpired(["codex"], 30, stderr="token=sk-secret")

    report = runner.run_pilot(
        runner.PilotConfig(
            m3_run_id="m3-pilot-2026-08-03-002",
            evaluation_stage="pilot",
            theme_id="familiar-consumer-friction",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=StubBaselineAdapter(exc=baseline_error),
        pipeline_adapter=pipeline,
        preflight_checks=False,
    )

    assert report["baseline_status"] == "failed"
    assert report["baseline_failure_category"] == "TIMEOUT"
    assert report["cross_domain_status"] == "passed"
    assert report["retries"]["cross-domain"] == 1
    assert report["retries"]["cliche_review"] == 1
    assert "sk-secret" not in json.dumps(report)
    assert "[REDACTED_SECRET]" in json.dumps(report)


def test_run_pilot_records_total_execution_failure_without_fake_fallback(tmp_path):
    report = runner.run_pilot(
        runner.PilotConfig(
            m3_run_id="m3-pilot-2026-08-03-002",
            evaluation_stage="pilot",
            theme_id="familiar-consumer-friction",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=StubBaselineAdapter(output=[]),
        pipeline_adapter=StubPipelineAdapter(exc=new_product_poc.AgentOutputError("malformed token=sk-secret")),
        preflight_checks=False,
    )

    assert report["multi_agent_status"] == "failed"
    assert report["heretic_status"] == "failed"
    assert report["initial_idea_count"] == 0
    assert report["final_productized_count"] == 0
    assert report["schema_validation_result"] == "passed"
    assert "sk-secret" not in json.dumps(report)


def test_run_pilot_reports_controlled_total_ideation_failure_as_not_reached(tmp_path):
    report = runner.run_pilot(
        runner.PilotConfig(
            m3_run_id="m3-pilot-2026-08-03-004",
            evaluation_stage="pilot",
            theme_id="familiar-consumer-friction",
            codex_cli="python",
            output_root=tmp_path,
            timeout_seconds=30,
        ),
        baseline_adapter=StubBaselineAdapter(),
        pipeline_adapter=EmptyPipelineAdapter(),
        preflight_checks=False,
    )

    assert report["multi_agent_status"] == "failed"
    assert report["initial_idea_count"] == 0
    assert report["mutation_count"] == 0
    assert report["cliche_detector_status"] == "not_reached"
    assert report["productizer_status"] == "not_reached"
    assert report["final_productized_count"] == 0
    assert report["schema_validation_result"] == "passed"


def test_historical_blocked_run_artifact_is_not_modified():
    historical = ROOT / "docs" / "m3-evaluation" / "m3-pilot-2026-08-03-001-comparison.json"
    before = historical.read_text(encoding="utf-8")

    assert json.loads(before)["run_id"] == "m3-pilot-2026-08-03-001"
    assert historical.read_text(encoding="utf-8") == before
