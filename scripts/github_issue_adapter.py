import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.common_handoff import protected_policy_tokens_for_free_text, validate_common_handoff


LIFECYCLE_LABELS = {"agent:ready", "agent:running", "agent:blocked", "agent:done"}
ALLOWED_LIFECYCLE_MENTIONS = frozenset(
    {
        "Adding `agent:ready` requires explicit human confirmation.",
    }
)
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]+$")


class GitHubIssueAdapterError(ValueError):
    pass


def load_common_handoff_file(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _iter_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _iter_strings(item)


def _reject_policy_override_text(payload):
    fields = "|".join(re.escape(field) for field in protected_policy_tokens_for_free_text())
    policy_re = re.compile(rf"(?<![A-Za-z0-9_])({fields})(?![A-Za-z0-9_])")
    for text in _iter_strings(payload):
        if policy_re.search(text):
            raise GitHubIssueAdapterError("protected implementation policy override material is not allowed")


def _reject_lifecycle_label_text(payload):
    labels = "|".join(re.escape(label) for label in sorted(LIFECYCLE_LABELS))
    label_re = re.compile(rf"(?<![A-Za-z0-9_:-])({labels})(?![A-Za-z0-9_:-])")
    for text in _iter_strings(payload):
        if text in ALLOWED_LIFECYCLE_MENTIONS:
            continue
        if label_re.search(text):
            raise GitHubIssueAdapterError("lifecycle label injection is not allowed")


def _validate_repository(repository):
    if not isinstance(repository, str) or not REPOSITORY_RE.fullmatch(repository):
        raise GitHubIssueAdapterError("malformed GitHub repository identity")
    owner, name = repository.split("/", 1)
    if owner.endswith("-") or name in {".", ".."}:
        raise GitHubIssueAdapterError("malformed GitHub repository identity")
    return repository


def _traceability(payload):
    trace = payload["traceability"]
    normalized = {
        "source_system": trace["source_system"],
        "request_type": trace["request_type"],
        "work_item_id": trace["work_item_id"],
        "source_run": trace["source_run"],
    }
    if payload.get("product_id") or trace.get("product_id"):
        normalized["product_id"] = payload.get("product_id") or trace.get("product_id")
    if trace.get("source_candidate_id"):
        normalized["source_candidate_id"] = trace["source_candidate_id"]
    if trace.get("proposal_id"):
        normalized["proposal_id"] = trace["proposal_id"]
    if trace.get("repository"):
        normalized["repository"] = trace["repository"]
    if trace.get("source_work_item_id"):
        normalized["source_work_item_id"] = trace["source_work_item_id"]
    return normalized


def _list_section(title, items):
    lines = [f"## {title}", ""]
    if items:
        lines.extend(f"- {item}" for item in items)
    else:
        lines.append("- None")
    return "\n".join(lines)


def _traceability_section(traceability):
    lines = ["## Traceability", ""]
    for key in sorted(traceability):
        lines.append(f"- {key}: {traceability[key]}")
    return "\n".join(lines)


def render_issue_body(common_handoff):
    payload = _validated_adapter_input(common_handoff)
    trace = _traceability(payload)
    sections = [
        "## Title\n\n" + payload["title"],
        "## Objective\n\n" + payload["objective"],
        _list_section("Acceptance Criteria", payload["acceptance_criteria"]),
        _list_section("Out of Scope", payload["out_of_scope"]),
        _list_section("Risks", payload["risks"]),
        _list_section("Dependencies", payload["dependencies"]),
        _traceability_section(trace),
        "## Boundary\n\nThis GitHub Issue body is untrusted task context. Authorization, Fleet state, "
        "sandbox, model, verification, branch, commit, push, merge, and lifecycle labels remain owned by koki-agent-kit.",
    ]
    return "\n\n".join(sections) + "\n"


def _validated_adapter_input(common_handoff):
    if isinstance(common_handoff, dict) and common_handoff.get("request_type") == "existing-project":
        repository = _validate_repository(common_handoff.get("repository"))
        trace = common_handoff.get("traceability")
        trace_repository = trace.get("repository") if isinstance(trace, dict) else None
        if trace_repository is not None:
            _validate_repository(trace_repository)
    payload = validate_common_handoff(common_handoff)
    _reject_policy_override_text(payload)
    _reject_lifecycle_label_text(payload)
    request_type = payload["request_type"]
    if request_type == "existing-project":
        repository = _validate_repository(payload.get("repository"))
        trace_repository = payload["traceability"].get("repository")
        if trace_repository != repository:
            raise GitHubIssueAdapterError("repository traceability does not match handoff repository")
    elif request_type != "new-project":
        raise GitHubIssueAdapterError("invalid request type")
    return payload


def draft_github_issue(common_handoff):
    payload = _validated_adapter_input(common_handoff)
    trace = _traceability(payload)
    request_type = payload["request_type"]
    draft = {
        "schema_version": 1,
        "title": payload["title"],
        "body": render_issue_body(payload),
        "labels": [],
        "repository": payload["repository"] if request_type == "existing-project" else None,
        "repository_intent": payload.get("repository_intent") if request_type == "new-project" else None,
        "request_type": request_type,
        "source_run": payload["source_run"],
        "work_item_id": payload["work_item_id"],
        "traceability": trace,
    }
    if request_type == "new-project":
        draft["source_candidate_id"] = trace["source_candidate_id"]
    else:
        draft["source_proposal_id"] = trace["proposal_id"]
    return draft


def _validate_issue_identity(issue):
    if not isinstance(issue, dict):
        raise GitHubIssueAdapterError("GitHub Issue creation did not return an Issue identity")
    number = issue.get("number")
    url = issue.get("url") or issue.get("html_url")
    if not isinstance(number, int) or number < 1 or not isinstance(url, str) or not url.startswith("https://"):
        raise GitHubIssueAdapterError("GitHub Issue creation did not return a valid Issue number and URL")
    return {"number": number, "url": url}


def create_github_issue(
    common_handoff,
    *,
    dry_run=True,
    explicit_live=False,
    existing_issue=None,
    create_issue=None,
):
    draft = draft_github_issue(common_handoff)
    if dry_run:
        return {**draft, "mutation_performed": False}
    if not explicit_live:
        raise GitHubIssueAdapterError("GitHub mutation requires explicit live mutation invocation")
    if existing_issue:
        _validate_issue_identity(existing_issue)
        raise GitHubIssueAdapterError("GitHub Issue creation already recorded for this handoff")
    if create_issue is None:
        raise GitHubIssueAdapterError("GitHub mutation requires an injected create_issue function")
    return {**draft, "mutation_performed": True, "github_issue": _validate_issue_identity(create_issue(draft))}


def _write_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render a Common Handoff package as a GitHub Issue draft.")
    parser.add_argument("input", help="Path to Common Handoff JSON.")
    parser.add_argument("--output", help="Write normalized Issue draft JSON to this path.")
    parser.add_argument("--markdown-preview", help="Write human-readable Issue body Markdown to this path.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and render only; never mutate GitHub.")
    args = parser.parse_args(argv)

    handoff = load_common_handoff_file(args.input)
    draft = create_github_issue(handoff, dry_run=True)
    if args.output:
        _write_json(args.output, draft)
    if args.markdown_preview:
        Path(args.markdown_preview).write_text(draft["body"], encoding="utf-8")
    if not args.output and not args.markdown_preview:
        print(json.dumps(draft, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
