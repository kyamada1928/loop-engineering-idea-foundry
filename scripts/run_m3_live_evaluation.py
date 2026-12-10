#!/usr/bin/env python3
"""Host-side runner for the M3 full three-theme live evaluation."""

import argparse
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

try:
    from scripts import m3_live_common as common
    from scripts import new_product_poc
    from scripts.run_m3_live_pilot import BaselineCodexAdapter
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import m3_live_common as common
    from scripts import new_product_poc
    from scripts.run_m3_live_pilot import BaselineCodexAdapter


class EvaluationRunnerError(RuntimeError):
    pass


@dataclass(frozen=True)
class EvaluationConfig:
    m3_run_id: str
    evaluation_stage: str
    codex_cli: str
    output_root: Path
    timeout_seconds: int


def load_fixed_themes(path=None):
    try:
        themes = common.load_fixed_themes(path or common.THEMES_PATH)
    except ValueError as exc:
        raise EvaluationRunnerError(str(exc)) from exc
    validate_final_theme_ids(theme["theme_id"] for theme in themes)
    return themes


def validate_final_theme_ids(theme_ids):
    ids = tuple(theme_ids)
    if len(ids) != 3:
        raise EvaluationRunnerError("final evaluation requires exactly 3 fixed themes")
    if ids != common.FIXED_THEME_IDS:
        if set(ids) != set(common.FIXED_THEME_IDS):
            raise EvaluationRunnerError("final evaluation must not omit or replace fixed themes")
        raise EvaluationRunnerError("final evaluation must use fixture theme order")


def calculate_go_no_go(theme_results, *, cost_acceptable, stability_acceptable):
    return common.calculate_go_no_go(
        theme_results,
        cost_acceptable=cost_acceptable,
        stability_acceptable=stability_acceptable,
    )


def make_live_adapters(config):
    return (
        BaselineCodexAdapter(config.codex_cli, config.output_root),
        new_product_poc.CodexCliAgentAdapter(
            codex_command=(config.codex_cli, "exec"),
            work_dir=config.output_root,
            timeout_seconds=config.timeout_seconds,
        ),
    )


def _artifact_paths(config):
    artifact_root = config.output_root / common.ARTIFACT_DIR
    return {
        "raw_run_path": config.output_root / "runs" / config.m3_run_id,
        "artifact_root": artifact_root,
        "summary": artifact_root / f"{config.m3_run_id}-summary.md",
        "comparison": artifact_root / f"{config.m3_run_id}-comparison.json",
    }


def preflight(config):
    if config.evaluation_stage != "final":
        raise EvaluationRunnerError("this runner supports evaluation_stage=final only")
    if config.m3_run_id in common.HISTORICAL_RUN_IDS:
        raise EvaluationRunnerError("historical run must not be overwritten")
    for path in _artifact_paths(config).values():
        if path.exists() and path.name != common.ARTIFACT_DIR.name:
            raise EvaluationRunnerError(f"output already exists: {path}")
    required = [common.THEMES_PATH, common.SCHEMA_PATH, config.output_root / "scripts" / "new_product_poc.py"]
    for path in required:
        if not path.exists():
            raise EvaluationRunnerError(f"required path missing: {path}")
    binary = shutil.which(config.codex_cli) if os.sep not in str(config.codex_cli) else config.codex_cli
    if not binary:
        raise EvaluationRunnerError(f"Codex CLI binary missing: {config.codex_cli}")
    if not os.access(binary, os.X_OK):
        raise EvaluationRunnerError(f"Codex CLI binary is not executable: {config.codex_cli}")
    load_fixed_themes()


def _adapter_for(theme_id, default_adapter, adapters):
    if adapters and theme_id in adapters:
        return adapters[theme_id]
    return default_adapter


def _write_summary(path, report, comparison):
    lines = [
        f"# {report['m3_run_id']} M3 Three-Theme Evaluation Summary",
        "",
        f"- Evaluation stage: {report['evaluation_stage']}",
        f"- Theme count: {len(comparison['themes'])}",
        f"- Theme order: {', '.join(theme['theme_id'] for theme in comparison['themes'])}",
        f"- Schema validation: {report['schema_validation_result']}",
        f"- Go / No-Go: {comparison['go_no_go']['decision']}",
        f"- Human intervention count: {report['human_intervention_count']}",
        f"- Codex usage: {report['codex_usage'] if report['codex_usage'] is not None else 'not recorded'}",
        "",
        "## Theme Status",
        "",
    ]
    for theme_id, status in report["theme_status"].items():
        lines.append(
            f"- {theme_id}: baseline={status['baseline_status']}; multi-agent={status['multi_agent_status']}"
        )
    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- Historical runs m3-pilot-2026-08-03-001 through m3-pilot-2026-08-03-007 and m3-final-2026-08-13-001 are preserved.",
            "- Human quality scores were not fabricated.",
            "- This runner records execution evidence and calculates Go / No-Go; it does not claim multi-agent superiority.",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_evaluation(
    config,
    baseline_adapter=None,
    pipeline_adapter=None,
    baseline_adapters=None,
    pipeline_adapters=None,
    preflight_checks=True,
):
    start = time.monotonic()
    if preflight_checks:
        preflight(config)
    themes = load_fixed_themes()
    validate_final_theme_ids(theme["theme_id"] for theme in themes)
    paths = _artifact_paths(config)
    paths["raw_run_path"].mkdir(parents=True, exist_ok=False)

    live_baseline, live_pipeline = make_live_adapters(config)
    baseline_adapter = baseline_adapter or live_baseline
    pipeline_adapter = pipeline_adapter or live_pipeline
    if pipeline_adapter is live_pipeline and isinstance(pipeline_adapter, new_product_poc.FakeAgentAdapter):
        raise EvaluationRunnerError("FakeAgentAdapter must not be used as a live evaluation fallback")

    theme_results = []
    theme_status = {}
    retries = {}
    failures = {}
    uncontrolled = []
    evidence = (
        "Execution evidence was recorded by the host-side M3 three-theme evaluation runner. "
        "Human quality scores were not fabricated."
    )
    for theme in themes:
        theme_id = theme["theme_id"]
        executed = common.execute_theme_pair(
            theme,
            _adapter_for(theme_id, baseline_adapter, baseline_adapters),
            _adapter_for(theme_id, pipeline_adapter, pipeline_adapters),
            config.output_root,
            paths["raw_run_path"] / theme_id,
            config.m3_run_id,
            config.timeout_seconds,
        )
        theme_status[theme_id] = {
            "baseline_status": executed["baseline_status"],
            "multi_agent_status": executed["multi_agent_status"],
        }
        retries[theme_id] = executed["retries"]
        if executed["failures"]:
            failures[theme_id] = executed["failures"]
        if executed["uncontrolled_exception"]:
            uncontrolled.append({"theme_id": theme_id, **executed["uncontrolled_exception"]})
        notes = {
            "human_judgment_notes": [
                "Human quality scores were not fabricated; the final runner records execution evidence only."
            ],
            "automated_measure_notes": [
                "All three fixed themes were executed in fixture order.",
                "The normal-prompt baseline and live multi-agent pipeline were recorded separately.",
                f"Theme {theme_id} multi-agent status was {executed['multi_agent_status']}.",
            ],
        }
        theme_results.append(
            common.build_theme_result(
                theme_id,
                f"runs/{config.m3_run_id}/{theme_id}",
                len(executed["baseline_output"]),
                executed["summary"].get("productized_count", 0),
                executed["product_ids"],
                evidence,
                notes,
            )
        )

    usage = getattr(baseline_adapter, "codex_usage", None)
    usage_fields = common.usage_fields_from_record(usage)
    cost_acceptable = common.evaluate_cost_acceptable(
        total_tokens=usage_fields["total_tokens"],
        usage_based_api_billing=usage_fields["usage_based_api_billing"],
    )
    execution_stable = all(
        status["multi_agent_status"] == "passed" for status in theme_status.values()
    ) and not uncontrolled
    comparison = {
        "run_id": config.m3_run_id,
        "evaluation_stage": "final",
        "themes": theme_results,
        "go_no_go": calculate_go_no_go(
            theme_results,
            cost_acceptable=cost_acceptable,
            stability_acceptable=execution_stable,
        ),
    }
    schema_result, schema_errors = common.validate_comparison(comparison)
    if schema_result != "passed":
        comparison["go_no_go"] = calculate_go_no_go(
            theme_results,
            cost_acceptable=cost_acceptable,
            stability_acceptable=False,
        )
        schema_result, schema_errors = common.validate_comparison(comparison)
    common.write_json(paths["comparison"], comparison)
    report = {
        "m3_run_id": config.m3_run_id,
        "evaluation_stage": "final",
        "raw_run_path": f"runs/{config.m3_run_id}",
        "codex_cli_version": getattr(baseline_adapter, "version", "unavailable"),
        "theme_status": theme_status,
        "retries": retries,
        "failures": failures,
        "schema_validation_result": schema_result,
        "schema_validation_errors": schema_errors,
        "elapsed_time_seconds": round(time.monotonic() - start, 3),
        "codex_usage": usage,
        "human_intervention_count": 0,
        "uncontrolled_exceptions": uncontrolled,
        "go_no_go": comparison["go_no_go"],
    }
    _write_summary(paths["summary"], report, comparison)
    common.write_json(paths["raw_run_path"] / "COMPLETION_REPORT.json", report)
    return report


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Run the M3 full three-theme live evaluation from a macOS host shell."
    )
    parser.add_argument("--m3-run-id", required=True)
    parser.add_argument("--evaluation-stage", required=True, choices=["final"])
    parser.add_argument("--codex-cli", required=True)
    parser.add_argument("--output-root", type=Path, default=common.ROOT)
    parser.add_argument("--timeout-seconds", type=int, default=120)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    config = EvaluationConfig(
        m3_run_id=args.m3_run_id,
        evaluation_stage=args.evaluation_stage,
        codex_cli=args.codex_cli,
        output_root=args.output_root,
        timeout_seconds=args.timeout_seconds,
    )
    try:
        report = run_evaluation(config)
    except EvaluationRunnerError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report.get("uncontrolled_exceptions"):
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
