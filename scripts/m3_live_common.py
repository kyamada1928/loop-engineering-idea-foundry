"""Shared helpers for M3 live pilot and final evaluation runners."""

import json
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

try:
    from scripts import new_product_poc
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import new_product_poc


ROOT = Path(__file__).resolve().parents[1]
THEMES_PATH = ROOT / "tests" / "fixtures" / "m3-live-agent-evaluation" / "themes.json"
SCHEMA_PATH = ROOT / "schemas" / "m3-evaluation-run.schema.json"
ARTIFACT_DIR = Path("docs") / "m3-evaluation"
FIXED_THEME_IDS = (
    "familiar-consumer-friction",
    "physical-device-capability",
    "awkward-social-behavior",
)
HISTORICAL_RUN_IDS = frozenset(
    {
        "m3-pilot-2026-08-03-001",
        "m3-pilot-2026-08-03-002",
        "m3-pilot-2026-08-03-003",
        "m3-pilot-2026-08-03-004",
        "m3-pilot-2026-08-03-005",
        "m3-pilot-2026-08-03-006",
        "m3-pilot-2026-08-03-007",
        "m3-final-2026-08-13-001",
    }
)
M3_FINAL_TOTAL_TOKEN_THRESHOLD = 300_000


def load_fixed_themes(path=THEMES_PATH):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    themes = payload.get("themes") or []
    ids = tuple(theme.get("theme_id") for theme in themes)
    if ids != FIXED_THEME_IDS:
        raise ValueError("fixed theme fixture order mismatch")
    return themes


def load_selected_theme(path, theme_id):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    for theme in payload.get("themes", []):
        if theme.get("theme_id") == theme_id:
            return theme
    raise ValueError(f"theme not found: {theme_id}")


def failure_detail(exc):
    detail = str(exc)
    stderr = getattr(exc, "stderr", None)
    if stderr:
        detail = f"{detail}; stderr={stderr}"
    return new_product_poc._sanitize_codex_text(detail)


def copy_theme_for_poc(theme):
    return {
        "theme": theme["theme"],
        "target_user": theme["target_user"],
        "desired_experience": theme["normal_prompt_baseline"],
        "constraints": [
            "Use the fixed M3 theme text.",
            "Use the fixed normal-prompt baseline constraints.",
            "Do not prescribe a solution.",
        ],
        "prohibited_patterns": theme["input_conditions"]["same_forbidden_patterns"],
        "evaluation_priorities": ["novelty", "surprise", "build_interest", "usefulness"],
        "assumptions": [theme["selection_reason"]],
    }


def status_from_failure_map(agent, summary):
    return "failed" if agent in summary.get("failures", {}) else "passed"


def failure_category(exc):
    text = new_product_poc._sanitize_codex_text(str(exc))
    if "category=" in text:
        return text.split("category=", 1)[1].split(";", 1)[0]
    if isinstance(exc, subprocess.TimeoutExpired) or "timeout" in text.lower():
        return "TIMEOUT"
    if "non-json" in text.lower() or "non-array" in text.lower() or "malformed" in text.lower():
        return "OUTPUT_FORMAT_OR_PARSE_FAILURE"
    return "OTHER"


def empty_scores(evidence):
    return {
        axis: {"baseline": 1, "multi_agent": 1, "evidence": [evidence]}
        for axis in [
            "novelty",
            "surprise",
            "build_interest",
            "usefulness",
            "agent_diversity",
            "duplication_cliche_rate",
            "schema_validity",
            "execution_stability",
            "codex_usage",
            "human_intervention_count",
        ]
    }


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate_comparison(comparison):
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(comparison))
    return ("failed" if errors else "passed", [error.message for error in errors])


def product_ids_from_result(raw_result):
    return [
        item["product"]["product_id"]
        for item in raw_result.get("final_report", {}).get("final_3", [])
        if item.get("product", {}).get("product_id")
    ]


def _relocate_run_output(raw_path, dest):
    raw_path = Path(raw_path)
    dest = Path(dest)
    if raw_path == dest or not raw_path.exists():
        return
    for child in raw_path.iterdir():
        target = dest / child.name
        if target.exists():
            continue
        child.rename(target)
    if not any(raw_path.iterdir()):
        raw_path.rmdir()


def execute_theme_pair(theme, baseline_adapter, pipeline_adapter, output_root, raw_run_path, run_id, timeout_seconds):
    raw_run_path = Path(raw_run_path)
    raw_run_path.mkdir(parents=True, exist_ok=True)
    retries = {}
    failures = {}
    baseline_output = []
    baseline_status = "passed"
    baseline_failure_category = None
    uncontrolled_exception = None
    try:
        baseline_output = baseline_adapter.run_baseline(theme, timeout_seconds)
    except Exception as exc:
        baseline_status = "failed"
        baseline_failure_category = failure_category(exc)
        failures["baseline"] = failure_detail(exc)
        if not isinstance(exc, new_product_poc.AgentOutputError):
            uncontrolled_exception = {"type": type(exc).__name__, "message": failure_detail(exc)}
    write_json(raw_run_path / "BASELINE_OUTPUT.json", baseline_output)

    multi_status = "passed"
    raw_result = {
        "run_id": None,
        "run_path": str(raw_run_path),
        "summary": {},
        "final_report": {"final_3": []},
    }
    try:
        raw_result = new_product_poc.run_new_product_poc(
            Path(output_root) / "runs",
            copy_theme_for_poc(theme),
            adapter=pipeline_adapter,
            today=f"{run_id}-{theme['theme_id']}",
        )
    except Exception as exc:
        multi_status = "failed"
        failures["multi_agent"] = failure_detail(exc)
        if not isinstance(exc, new_product_poc.AgentOutputError):
            uncontrolled_exception = {"type": type(exc).__name__, "message": failure_detail(exc)}

    raw_path = Path(raw_result.get("run_path") or raw_run_path)
    _relocate_run_output(raw_path, raw_run_path)
    summary = raw_result.get("summary") or {}
    retries.update(summary.get("retries", {}))
    failures.update(summary.get("failures", {}))
    if summary.get("status") == "FAILED_CONTROLLED":
        multi_status = "failed"
    return {
        "theme_id": theme["theme_id"],
        "baseline_output": baseline_output,
        "baseline_status": baseline_status,
        "baseline_failure_category": baseline_failure_category,
        "raw_result": raw_result,
        "summary": summary,
        "multi_agent_status": multi_status,
        "retries": retries,
        "failures": failures,
        "product_ids": product_ids_from_result(raw_result),
        "uncontrolled_exception": uncontrolled_exception,
    }


def build_theme_result(theme_id, recording_prefix, baseline_count, multi_count, product_ids, evidence, notes):
    return {
        "theme_id": theme_id,
        "comparison": {
            "baseline": {
                "source_type": "baseline",
                "recording_path": f"{recording_prefix}/BASELINE_OUTPUT.json",
                "idea_count": baseline_count,
            },
            "multi_agent": {
                "source_type": "multi_agent",
                "recording_path": f"{recording_prefix}/12_FINAL_REPORT.json",
                "idea_count": multi_count,
            },
        },
        "scores": empty_scores(evidence),
        "winner": "tie",
        "prototype_candidate_ids": product_ids,
        "human_judgment_notes": notes["human_judgment_notes"],
        "automated_measure_notes": notes["automated_measure_notes"],
    }


def evaluate_cost_acceptable(*, total_tokens, usage_based_api_billing):
    if usage_based_api_billing:
        return False
    if total_tokens is None or isinstance(total_tokens, bool) or not isinstance(total_tokens, int):
        return False
    if total_tokens < 0:
        return False
    return total_tokens <= M3_FINAL_TOTAL_TOKEN_THRESHOLD


def usage_fields_from_record(usage):
    if isinstance(usage, dict):
        return {
            "total_tokens": usage.get("total_tokens"),
            "usage_based_api_billing": bool(usage.get("usage_based_api_billing", False)),
        }
    return {"total_tokens": None, "usage_based_api_billing": False}


def build_cost_policy_reason(
    *,
    wins,
    prototype_count,
    cost_acceptable,
    stability_acceptable,
    cost_record,
    run_id=None,
):
    quality_ok = wins >= 2 and prototype_count >= 1
    decision = "GO" if quality_ok and cost_acceptable and stability_acceptable else "NO-GO"
    total = cost_record.get("total_tokens")
    threshold = cost_record.get("threshold_total_tokens", M3_FINAL_TOTAL_TOKEN_THRESHOLD)
    parts = [
        (
            f"Quality criterion {'passed' if quality_ok else 'failed'}: "
            f"multi_agent_theme_wins={wins} and prototype_candidate_count={prototype_count}."
        ),
        f"Stability criterion {'passed' if stability_acceptable else 'failed'}.",
    ]
    if total is None:
        parts.append("Codex usage was missing; cost failed closed.")
    else:
        parts.append(
            f"Recovered usage was {total} total tokens against the adopted threshold of {threshold}."
        )
    if cost_record.get("policy_adopted_after_run"):
        adopted_run = run_id or "m3-final-2026-08-13-001"
        parts.append(f"Cost policy was adopted after run {adopted_run}.")
    if cost_record.get("usage_based_api_billing"):
        parts.append("Usage-based OpenAI API billing was used.")
    else:
        parts.append("Usage-based OpenAI API billing was not used.")
    parts.append(f"Final decision is {decision}.")
    return " ".join(parts)


def apply_cost_policy_to_comparison(comparison, cost_record):
    updated = json.loads(json.dumps(comparison))
    record = dict(cost_record)
    cost_ok = evaluate_cost_acceptable(
        total_tokens=record.get("total_tokens"),
        usage_based_api_billing=bool(record.get("usage_based_api_billing", False)),
    )
    stability_ok = bool((updated.get("go_no_go") or {}).get("stability_acceptable", False))
    go_no_go = calculate_go_no_go(
        updated.get("themes") or [],
        cost_acceptable=cost_ok,
        stability_acceptable=stability_ok,
    )
    go_no_go["reason"] = build_cost_policy_reason(
        wins=go_no_go["multi_agent_theme_wins"],
        prototype_count=go_no_go["prototype_candidate_count"],
        cost_acceptable=cost_ok,
        stability_acceptable=stability_ok,
        cost_record=record,
        run_id=updated.get("run_id"),
    )
    updated["cost_record"] = record
    updated["go_no_go"] = go_no_go
    return updated


def calculate_go_no_go(theme_results, *, cost_acceptable, stability_acceptable):
    wins = sum(1 for theme in theme_results if theme.get("winner") == "multi_agent")
    prototype_ids = []
    for theme in theme_results:
        for product_id in theme.get("prototype_candidate_ids") or []:
            if product_id not in prototype_ids:
                prototype_ids.append(product_id)
    prototype_count = min(len(prototype_ids), 9)
    go = wins >= 2 and prototype_count >= 1 and cost_acceptable and stability_acceptable
    if go:
        reason = (
            f"Multi-agent won {wins} of 3 themes, produced {prototype_count} prototype candidate(s), "
            "and met cost and stability thresholds."
        )
    else:
        reason = (
            f"Final Go/No-Go is NO-GO: multi_agent_theme_wins={wins}, "
            f"prototype_candidate_count={prototype_count}, "
            f"cost_acceptable={str(cost_acceptable).lower()}, "
            f"stability_acceptable={str(stability_acceptable).lower()}. "
            "Human quality scores were not fabricated."
        )
    return {
        "multi_agent_theme_wins": wins,
        "prototype_candidate_count": prototype_count,
        "cost_acceptable": cost_acceptable,
        "stability_acceptable": stability_acceptable,
        "decision": "GO" if go else "NO-GO",
        "reason": reason,
    }
