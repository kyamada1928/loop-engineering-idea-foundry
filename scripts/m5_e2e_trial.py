import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.common_handoff import build_existing_project_common_handoff
from scripts.github_issue_adapter import draft_github_issue


M4_TRIAL = ROOT / "docs" / "m4-managed-trial" / "bookShelf-m4-managed-trial.json"
LIVE_WORK_ITEM_ID = "M5-3-BOOKSHELF-EVO-001"
LIVE_OUT_OF_SCOPE = [
    "Adding `agent:ready` requires explicit human confirmation.",
    "Automatic merge.",
    "Direct BookShelf source mutation by idea-foundry.",
]
VALID_STATES = {
    "PREPARED",
    "ISSUE_CREATED_PENDING_HUMAN_CONFIRMATION",
    "AGENT_READY",
    "AGENT_RUNNING",
    "PR_READY_FOR_HUMAN_REVIEW",
    "MERGED",
    "AGENT_DONE",
    "BLOCKED",
}


class E2ETraceabilityError(ValueError):
    pass


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_evo001_common_handoff(source_path=M4_TRIAL):
    source = _load_json(source_path)
    handoff_request = copy.deepcopy(source["handoff_dry_run"]["handoff_request"])
    if handoff_request.get("proposal_id") != "EVO-001":
        raise E2ETraceabilityError("EVO-001 source handoff is missing")
    if handoff_request.get("repository") != "kyamada1928/BookShelf":
        raise E2ETraceabilityError("BookShelf repository identity is not kyamada1928/BookShelf")
    source_work_item_id = handoff_request["work_item_id"]
    handoff_request["work_item_id"] = LIVE_WORK_ITEM_ID
    handoff_request["out_of_scope"] = list(LIVE_OUT_OF_SCOPE)
    handoff_request.setdefault("traceability", {})["source_work_item_id"] = source_work_item_id
    return build_existing_project_common_handoff(handoff_request)


def build_trial_artifact(common_handoff):
    draft = draft_github_issue(common_handoff)
    source_trace = common_handoff.get("traceability") or {}
    traceability = {
        "source_system": common_handoff["source_system"],
        "source_run": common_handoff["source_run"],
        "work_item_id": common_handoff["work_item_id"],
        "product_id": common_handoff["product_id"],
        "proposal_id": common_handoff["proposal_id"],
        "github_issue": None,
        "agent_kit": None,
        "implementation_pr": None,
        "terminal_agent_done": None,
    }
    if source_trace.get("source_work_item_id"):
        traceability["source_work_item_id"] = source_trace["source_work_item_id"]
    return {
        "schema_version": 1,
        "trial_id": "m5-3-bookshelf-evo-001",
        "state": "PREPARED",
        "target_repository": common_handoff["repository"],
        "common_handoff": common_handoff,
        "issue_draft": draft,
        "traceability": traceability,
        "safety": {
            "direct_target_source_mutation_by_idea_foundry": False,
            "automatic_agent_ready": False,
            "automatic_merge": False,
        },
    }


def _issue_identity(number, url):
    if not isinstance(number, int) or number < 1 or not isinstance(url, str) or not url.startswith("https://"):
        raise E2ETraceabilityError("invalid GitHub Issue identity")
    return {"number": number, "url": url}


def record_github_issue_identity(artifact, *, number, url, human_confirmed):
    updated = copy.deepcopy(artifact)
    updated["state"] = "AGENT_READY" if human_confirmed else "ISSUE_CREATED_PENDING_HUMAN_CONFIRMATION"
    updated["traceability"]["github_issue"] = {
        **_issue_identity(number, url),
        "agent_ready_initially_present": False,
        "human_confirmed": bool(human_confirmed),
    }
    return validate_trial_artifact(updated)


def record_pr_identity(artifact, *, number, url, review_state):
    if review_state not in {"PR_READY_FOR_HUMAN_REVIEW", "MERGED"}:
        raise E2ETraceabilityError("invalid PR review state")
    updated = copy.deepcopy(artifact)
    updated["state"] = review_state
    updated["traceability"]["implementation_pr"] = {**_issue_identity(number, url), "review_state": review_state}
    return validate_trial_artifact(updated)


def record_agent_done(artifact, *, observed_agent_done=False, merged_pr_sha=None):
    if not observed_agent_done:
        raise E2ETraceabilityError("terminal agent:done requires observed evidence")
    if not isinstance(merged_pr_sha, str) or not merged_pr_sha.strip():
        raise E2ETraceabilityError("terminal agent:done requires merged PR SHA evidence")
    updated = copy.deepcopy(artifact)
    updated["state"] = "AGENT_DONE"
    updated["traceability"]["terminal_agent_done"] = {"observed": True, "merged_pr_sha": merged_pr_sha.strip()}
    return validate_trial_artifact(updated)


def validate_trial_artifact(artifact):
    if not isinstance(artifact, dict):
        raise E2ETraceabilityError("invalid trial artifact")
    if artifact.get("state") not in VALID_STATES:
        raise E2ETraceabilityError("invalid trial artifact state")
    trace = artifact.get("traceability")
    if not isinstance(trace, dict) or trace.get("proposal_id") != "EVO-001":
        raise E2ETraceabilityError("invalid trial artifact traceability")
    issue = trace.get("github_issue")
    if issue is not None:
        try:
            _issue_identity(issue.get("number"), issue.get("url"))
        except E2ETraceabilityError as exc:
            raise E2ETraceabilityError("invalid trial artifact GitHub Issue evidence") from exc
        if issue.get("agent_ready_initially_present") is not False:
            raise E2ETraceabilityError("invalid trial artifact GitHub Issue evidence")
    if artifact.get("state") == "AGENT_DONE":
        issue = trace.get("github_issue")
        if not isinstance(issue, dict):
            raise E2ETraceabilityError("invalid trial artifact terminal GitHub Issue evidence")
        if issue.get("terminal_label") != "agent:done" or issue.get("state") != "OPEN":
            raise E2ETraceabilityError("invalid trial artifact terminal GitHub Issue evidence")
        agent_kit = trace.get("agent_kit")
        if not isinstance(agent_kit, dict):
            raise E2ETraceabilityError("invalid trial artifact agent-kit evidence")
        if agent_kit.get("verification") != "PASS":
            raise E2ETraceabilityError("invalid trial artifact agent-kit evidence")
        if agent_kit.get("quality_gate") != "WARN":
            raise E2ETraceabilityError("invalid trial artifact Quality Gate evidence")
        if agent_kit.get("quality_gate_human_review_required") is not True:
            raise E2ETraceabilityError("invalid trial artifact Quality Gate evidence")
        if agent_kit.get("quality_gate_human_accepted") is not True:
            raise E2ETraceabilityError("invalid trial artifact Quality Gate evidence")
        for key in ("read_only_analysis_completed", "human_write_approval", "implementation_executed"):
            if agent_kit.get(key) is not True:
                raise E2ETraceabilityError("invalid trial artifact agent-kit evidence")
        pr = trace.get("implementation_pr")
        if not isinstance(pr, dict):
            raise E2ETraceabilityError("invalid trial artifact implementation PR evidence")
        try:
            _issue_identity(pr.get("number"), pr.get("url"))
        except E2ETraceabilityError as exc:
            raise E2ETraceabilityError("invalid trial artifact implementation PR evidence") from exc
        if pr.get("state") != "MERGED" or not pr.get("merged_at") or not pr.get("merge_sha"):
            raise E2ETraceabilityError("invalid trial artifact merged PR evidence")
        terminal = trace.get("terminal_agent_done")
        if not isinstance(terminal, dict) or terminal.get("observed") is not True:
            raise E2ETraceabilityError("invalid trial artifact terminal evidence")
        safety = artifact.get("safety")
        if not isinstance(safety, dict):
            raise E2ETraceabilityError("invalid trial artifact safety evidence")
        if safety.get("automatic_agent_ready") is not False:
            raise E2ETraceabilityError("invalid trial artifact safety evidence")
        if safety.get("automatic_merge") is not False:
            raise E2ETraceabilityError("invalid trial artifact safety evidence")
        if safety.get("direct_target_source_mutation_by_idea_foundry") is not False:
            raise E2ETraceabilityError("invalid trial artifact safety evidence")
    return artifact


def main(argv=None):
    common = build_evo001_common_handoff()
    artifact = build_trial_artifact(common)
    print(json.dumps(artifact, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
