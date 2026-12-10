#!/usr/bin/env python3
"""Host-side runner for the M3 one-theme live-agent pilot."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from jsonschema import Draft202012Validator

try:
    from scripts import m3_live_common as common
    from scripts import new_product_poc
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import m3_live_common as common
    from scripts import new_product_poc


ROOT = common.ROOT
THEMES_PATH = common.THEMES_PATH
SCHEMA_PATH = common.SCHEMA_PATH
ARTIFACT_DIR = common.ARTIFACT_DIR
HISTORICAL_RUN_IDS = common.HISTORICAL_RUN_IDS
AGENT_STATUS_KEYS = {
    "heretic": "heretic_status",
    "cross-domain": "cross_domain_status",
    "human-behavior": "human_behavior_status",
    "device-capability": "device_capability_status",
}


class PilotRunnerError(RuntimeError):
    pass


@dataclass(frozen=True)
class PilotConfig:
    m3_run_id: str
    evaluation_stage: str
    theme_id: str
    codex_cli: str
    output_root: Path
    timeout_seconds: int


class BaselineCodexAdapter:
    def __init__(self, codex_cli, work_dir, runner=subprocess.run):
        self.codex_cli = codex_cli
        self.work_dir = Path(work_dir)
        self.runner = runner
        self.version = _codex_version(codex_cli, runner=runner)

    def run_baseline(self, theme, timeout_seconds):
        prompt = _baseline_prompt(theme)
        with new_product_poc.tempfile.TemporaryDirectory(prefix="idea-foundry-m3-baseline-") as tmpdir:
            output_path = Path(tmpdir) / "last-message.json"
            command = (
                self.codex_cli,
                "exec",
                "--cd",
                str(self.work_dir),
                "--skip-git-repo-check",
                "--output-last-message",
                str(output_path),
                "-",
            )
            try:
                result = self.runner(
                    command,
                    cwd=self.work_dir,
                    input=prompt,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                    timeout=timeout_seconds,
                )
            except subprocess.TimeoutExpired as exc:
                stderr = new_product_poc._sanitize_codex_text(getattr(exc, "stderr", ""))
                raise new_product_poc.AgentOutputError(
                    new_product_poc._codex_error_message("baseline", "TIMEOUT", "baseline prompt", stderr=stderr)
                ) from exc
            if result.returncode != 0:
                stderr = new_product_poc._sanitize_codex_text(result.stderr)
                category = new_product_poc._classify_codex_failure(stderr, returncode=result.returncode)
                raise new_product_poc.AgentOutputError(
                    new_product_poc._codex_error_message(
                        "baseline", category, "codex cli exited before structured output", stderr=stderr
                    )
                )
            output = output_path.read_text(encoding="utf-8") if output_path.exists() else result.stdout
        try:
            payload = json.loads(output)
        except json.JSONDecodeError as exc:
            raise new_product_poc.AgentOutputError(
                new_product_poc._codex_error_message(
                    "baseline",
                    "OUTPUT_FORMAT_OR_PARSE_FAILURE",
                    f"codex cli returned non-json final message: {exc}",
                )
            ) from exc
        if not isinstance(payload, list):
            raise new_product_poc.AgentOutputError(
                new_product_poc._codex_error_message(
                    "baseline", "OUTPUT_FORMAT_OR_PARSE_FAILURE", "codex cli returned non-array output"
                )
            )
        return payload


def _baseline_prompt(theme):
    payload = {
        "mode": "m3_normal_prompt_baseline",
        "theme_id": theme["theme_id"],
        "prompt": theme["normal_prompt_baseline"],
        "theme": theme["theme"],
        "target_user": theme["target_user"],
        "input_conditions": theme["input_conditions"],
        "requirements": [
            "Use the supplied normal_prompt_baseline as the task.",
            "Use the same theme text and prohibited patterns as the multi-agent run.",
            "Return only a JSON array of baseline product idea records.",
            "Do not edit files, run repository commands, or call product implementation pipelines.",
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _codex_version(codex_cli, runner=subprocess.run):
    try:
        result = runner(
            (codex_cli, "--version"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=10,
        )
    except Exception as exc:  # pragma: no cover - preflight catches missing binary
        return f"unavailable: {type(exc).__name__}"
    return (result.stdout or result.stderr or "unavailable").strip()


def load_selected_theme(path, theme_id):
    try:
        return common.load_selected_theme(path, theme_id)
    except ValueError as exc:
        raise PilotRunnerError(str(exc)) from exc


def _artifact_paths(config):
    artifact_root = config.output_root / ARTIFACT_DIR
    return {
        "raw_run_path": config.output_root / "runs" / config.m3_run_id,
        "artifact_root": artifact_root,
        "summary": artifact_root / f"{config.m3_run_id}-summary.md",
        "comparison": artifact_root / f"{config.m3_run_id}-comparison.json",
    }


def preflight(config):
    if config.evaluation_stage not in {"pilot", "final"}:
        raise PilotRunnerError("evaluation stage must be one of: pilot, final")
    if config.evaluation_stage != "pilot":
        raise PilotRunnerError("this runner supports the one-theme pilot contract only")
    for path in _artifact_paths(config).values():
        if path.exists() and path.name != ARTIFACT_DIR.name:
            raise PilotRunnerError(f"output already exists: {path}")
    if config.m3_run_id in HISTORICAL_RUN_IDS:
        raise PilotRunnerError("historical run must not be overwritten")
    required = [THEMES_PATH, SCHEMA_PATH, config.output_root / "scripts" / "new_product_poc.py"]
    for path in required:
        if not path.exists():
            raise PilotRunnerError(f"required path missing: {path}")
    binary = shutil.which(config.codex_cli) if os.sep not in config.codex_cli else config.codex_cli
    if not binary:
        raise PilotRunnerError(f"Codex CLI binary missing: {config.codex_cli}")
    if not os.access(binary, os.X_OK):
        raise PilotRunnerError(f"Codex CLI binary is not executable: {config.codex_cli}")
    load_selected_theme(THEMES_PATH, config.theme_id)
    Draft202012Validator.check_schema(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))


def _status_from_failure_map(agent, summary):
    return common.status_from_failure_map(agent, summary)


def _empty_scores(evidence):
    return common.empty_scores(evidence)


def _build_comparison(config, theme, baseline_count, multi_count, product_ids, evidence):
    return {
        "run_id": config.m3_run_id,
        "evaluation_stage": config.evaluation_stage,
        "themes": [
            {
                "theme_id": theme["theme_id"],
                "comparison": {
                    "baseline": {
                        "source_type": "baseline",
                        "recording_path": f"runs/{config.m3_run_id}/BASELINE_OUTPUT.json",
                        "idea_count": baseline_count,
                    },
                    "multi_agent": {
                        "source_type": "multi_agent",
                        "recording_path": f"runs/{config.m3_run_id}/12_FINAL_REPORT.json",
                        "idea_count": multi_count,
                    },
                },
                "scores": _empty_scores(evidence),
                "winner": "tie",
                "prototype_candidate_ids": product_ids,
                "human_judgment_notes": [
                    "Human quality scores were not fabricated; the one-theme pilot runner records execution evidence only."
                ],
                "automated_measure_notes": [
                    "Exactly one fixed pilot theme was selected.",
                    "The normal-prompt baseline and live multi-agent pipeline were recorded separately.",
                    "This pilot comparison does not make the final three-theme M3 Go / No-Go decision.",
                ],
            }
        ],
        "go_no_go": {
            "multi_agent_theme_wins": 0,
            "prototype_candidate_count": len(product_ids),
            "cost_acceptable": False,
            "stability_acceptable": False,
            "decision": "NO-GO",
            "reason": "One-theme pilot record generated by the host-side runner; this is not the final full three-theme M3 Go / No-Go decision.",
        },
    }


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_summary(path, report):
    lines = [
        f"# {report['m3_run_id']} M3 One-Theme Pilot Summary",
        "",
        f"- Evaluation stage: {report['evaluation_stage']}",
        f"- Selected theme: {report['selected_theme_id']}",
        f"- Raw run ID: {report['raw_run_id']}",
        f"- Baseline status: {report['baseline_status']}",
        f"- Multi-agent status: {report['multi_agent_status']}",
        f"- Initial ideas: {report['initial_idea_count']}",
        f"- Final productized ideas: {report['final_productized_count']}",
        f"- Schema validation: {report['schema_validation_result']}",
        "- Final M3 Go / No-Go: not claimed",
        "",
        "## Agent Status",
        "",
        f"- Heretic: {report['heretic_status']}",
        f"- Cross-domain: {report['cross_domain_status']}",
        f"- Human Behavior: {report['human_behavior_status']}",
        f"- Device Capability: {report['device_capability_status']}",
        f"- Cliche Detector: {report['cliche_detector_status']}",
        f"- Productizer: {report['productizer_status']}",
        "",
        "## Notes",
        "",
        "- Historical runs m3-pilot-2026-08-03-001 through m3-pilot-2026-08-03-007 are preserved.",
        "- Human scores and unavailable Codex usage are not fabricated.",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_pilot(config, baseline_adapter=None, pipeline_adapter=None, preflight_checks=True):
    start = time.monotonic()
    if preflight_checks:
        preflight(config)
    theme = load_selected_theme(THEMES_PATH, config.theme_id)
    paths = _artifact_paths(config)
    paths["raw_run_path"].mkdir(parents=True, exist_ok=False)

    baseline_adapter = baseline_adapter or BaselineCodexAdapter(config.codex_cli, config.output_root)
    pipeline_adapter = pipeline_adapter or new_product_poc.CodexCliAgentAdapter(
        codex_command=(config.codex_cli, "exec"),
        work_dir=config.output_root,
        timeout_seconds=config.timeout_seconds,
    )

    executed = common.execute_theme_pair(
        theme,
        baseline_adapter,
        pipeline_adapter,
        config.output_root,
        paths["raw_run_path"],
        config.m3_run_id,
        config.timeout_seconds,
    )
    retries = executed["retries"]
    failures = executed["failures"]
    baseline_output = executed["baseline_output"]
    baseline_status = executed["baseline_status"]
    baseline_failure_category = executed["baseline_failure_category"]
    multi_status = executed["multi_agent_status"]
    raw_result = executed["raw_result"]
    summary = executed["summary"]
    product_ids = executed["product_ids"]
    evidence = "Execution evidence was recorded by the host-side M3 one-theme pilot runner."
    comparison = _build_comparison(
        config,
        theme,
        len(baseline_output),
        summary.get("productized_count", 0),
        product_ids,
        evidence,
    )
    _write_json(paths["comparison"], comparison)
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(comparison))
    schema_result = "failed" if errors else "passed"

    report = {
        "m3_run_id": config.m3_run_id,
        "evaluation_stage": config.evaluation_stage,
        "selected_theme_id": config.theme_id,
        "raw_run_id": raw_result.get("run_id") or config.m3_run_id,
        "raw_run_path": f"runs/{config.m3_run_id}",
        "codex_cli_version": getattr(baseline_adapter, "version", "unavailable"),
        "baseline_status": baseline_status,
        "baseline_failure_category": baseline_failure_category,
        "multi_agent_status": multi_status,
        "heretic_status": _status_from_failure_map("heretic", summary) if multi_status == "passed" else "failed",
        "cross_domain_status": _status_from_failure_map("cross-domain", summary) if multi_status == "passed" else "failed",
        "human_behavior_status": _status_from_failure_map("human-behavior", summary) if multi_status == "passed" else "failed",
        "device_capability_status": _status_from_failure_map("device-capability", summary) if multi_status == "passed" else "failed",
        "cliche_detector_status": summary.get("downstream_stage_status", {}).get(
            "cliche_review", "passed" if summary else "not_reached"
        ),
        "productizer_status": summary.get("downstream_stage_status", {}).get(
            "productizer", "passed" if summary.get("productized_count", 0) else "not_reached"
        ),
        "initial_idea_count": summary.get("initial_idea_count", 0),
        "merged_idea_count": summary.get("deduped_count", 0),
        "duplicate_count": max(summary.get("initial_idea_count", 0) - summary.get("deduped_count", 0), 0),
        "mutation_count": summary.get("mutated_count", 0),
        "shortlist_count": summary.get("shortlist_count", 0),
        "final_productized_count": summary.get("productized_count", 0),
        "retries": retries,
        "failures": failures,
        "schema_validation_result": schema_result,
        "schema_validation_errors": [error.message for error in errors],
        "elapsed_time_seconds": round(time.monotonic() - start, 3),
        "codex_usage": None,
        "human_intervention_count": 0,
    }
    _write_summary(paths["summary"], report)
    _write_json(paths["raw_run_path"] / "COMPLETION_REPORT.json", report)
    return report


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Run the M3 one-theme live-agent pilot from a macOS host shell.")
    parser.add_argument("--m3-run-id", required=True)
    parser.add_argument("--evaluation-stage", required=True, choices=["pilot", "final"])
    parser.add_argument("--theme-id", required=True)
    parser.add_argument("--codex-cli", required=True)
    parser.add_argument("--output-root", type=Path, default=ROOT)
    parser.add_argument("--timeout-seconds", type=int, default=120)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    config = PilotConfig(
        m3_run_id=args.m3_run_id,
        evaluation_stage=args.evaluation_stage,
        theme_id=args.theme_id,
        codex_cli=args.codex_cli,
        output_root=args.output_root,
        timeout_seconds=args.timeout_seconds,
    )
    try:
        report = run_pilot(config)
    except PilotRunnerError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
