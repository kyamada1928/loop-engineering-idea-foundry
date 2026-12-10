import argparse
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TRUSTED_PROJECT_ROOT = Path("/Users/example/workplaces")
BOOTSTRAP_STATES = (
    "PREPARED",
    "PENDING_HUMAN_REPOSITORY_APPROVAL",
    "APPROVED",
    "REPOSITORY_CREATED",
    "LOCAL_SCAFFOLD_CREATED",
    "FLEET_DISCOVERY_PENDING",
    "FLEET_ONBOARDING_PENDING",
    "WAITING_FOR_ACTIVE",
    "ACTIVE",
    "INITIAL_ISSUE_READY",
    "INITIAL_ISSUE_CREATED_PENDING_HUMAN_CONFIRMATION",
    "AGENT_READY",
    "BLOCKED",
)
SCAFFOLD_FILES = ["README.md", ".gitignore", ".agent-kit.yml", "AGENTS.md", "verify.sh"]
TRUSTED_GITIGNORE = ".venv/\n__pycache__/\n.pytest_cache/\nruns/\nstate/\n"
AGENT_KIT_VERSION = "0.2.1"
DEFAULT_LIMITS = {
    "maxRepairAttempts": 3,
    "maxReviewAttempts": 2,
    "maxChangedFiles": 20,
    "maxChangedLines": 1000,
    "timeoutMinutes": 30,
}
WRITABLE_PATHS = ["docs/**", "tests/**", "scripts/**", "README.md"]
PROTECTED_PATHS = [".env*", ".venv/**", ".pytest_cache/**", "runs/**", "state/**", "**/*.pem", "**/*.key"]
# Historical M7 repair / closeout identity constants. Live bootstrap operator preflight
# no longer authorizes mutation from these values; approved trial identity is authoritative.
M7_OPERATOR_TRIAL_ID = "M7-3A3-IDEA-2026-003-TRIAL"
M7_OPERATOR_CANDIDATE = "IDEA-2026-003"
M7_OPERATOR_REPOSITORY = "kyamada1928/return-deadline-theater"
M7_OPERATOR_LOCAL_PATH = "/Users/example/workplaces/return-deadline-theater"
M7_OPERATOR_COMMON_HANDOFF = "M7-3A3-IDEA-2026-003-COMMON-HANDOFF"
REPOSITORY_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
SHELL_META_RE = re.compile(r"[;&|`$<>*?()[\]{}!#'\"\\]")


class BootstrapperError(ValueError):
    pass


def _require_text(name, value):
    if not isinstance(value, str) or not value.strip():
        raise BootstrapperError(f"{name} is required")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise BootstrapperError(f"{name} contains control characters")
    return value.strip()


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def normalize_repository_name(repository_intent):
    intent = _require_text("repository_intent", repository_intent)
    if "/" in intent:
        parts = intent.split("/")
        if len(parts) != 2:
            raise BootstrapperError("repository name must be a single GitHub repository name or owner/name pair")
        name = parts[1]
    else:
        name = intent
    name = _require_text("repository name", name)
    if name in {".", ".."} or ".." in name:
        raise BootstrapperError("repository name must not contain dot traversal")
    if "/" in name or "\\" in name:
        raise BootstrapperError("repository name must not contain path separators")
    if SHELL_META_RE.search(name):
        raise BootstrapperError("repository name must not contain shell metacharacters")
    if not REPOSITORY_NAME_RE.fullmatch(name):
        raise BootstrapperError("repository name must use safe GitHub-compatible characters")
    if name.endswith(".git"):
        raise BootstrapperError("repository name must not masquerade as a Git metadata path")
    return name


def _resolve_local_path(repository_name, trusted_root, local_path_override=None):
    root = Path(trusted_root).expanduser().resolve(strict=False)
    if local_path_override is None:
        relative = PurePosixPath(repository_name)
    else:
        override = _require_text("local path", local_path_override)
        if override.startswith(("~", "$")):
            raise BootstrapperError("local path must not use shell or home expansion")
        override_path = PurePosixPath(override)
        if override_path.is_absolute():
            raise BootstrapperError("absolute local path override is not allowed")
        if SHELL_META_RE.search(override):
            raise BootstrapperError("local path must not contain shell metacharacters")
        relative = override_path
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise BootstrapperError("local path must stay within the trusted project root")
    intended = (root / Path(*relative.parts)).resolve(strict=False)
    if intended != root and root not in intended.parents:
        raise BootstrapperError("local path must stay within the trusted project root")
    return intended


def _readme_preview(payload):
    lines = [
        f"# {payload['title']}",
        "",
        payload["objective"].strip(),
        "",
        "## Bootstrap",
        "",
        f"- Product ID: {payload['product_id']}",
        f"- Source candidate: {payload['traceability']['source_candidate_id']}",
        f"- Implementation phase: {payload['implementation_phase']}",
        "- Bootstrap status: PENDING_HUMAN_REPOSITORY_APPROVAL",
        "",
    ]
    return "\n".join(lines)


def _yaml_scalar(value):
    text = str(value)
    if text.startswith(("*", "&", "!", "%", "@", "`")) or ": " in text or text in {"true", "false", "null", "yes", "no"}:
        return json.dumps(text)
    return text


def _agent_kit_config():
    return {
        "policy_source": "trusted_bootstrapper_defaults",
        "schema_version": 1,
        "agent_kit_version": AGENT_KIT_VERSION,
        "project_type": "python",
        "package_manager": "none",
        "sandbox": "workspace-write",
        "direct_main_push": False,
        "force_push": False,
        "branch_policy": "no_direct_main_push",
        "merge_policy": "human_review_required",
        "verification_command_ids": ["verify"],
        "writable_paths": list(WRITABLE_PATHS),
        "protected_paths": list(PROTECTED_PATHS),
        "limits": dict(DEFAULT_LIMITS),
    }


def _agent_kit_preview(config):
    lines = [
        "schemaVersion: 1",
        f"agentKitVersion: {config['agent_kit_version']}",
        "project:",
        "  type: python",
        "  packageManager: none",
        "  buildSystem: none",
        "  dependencyManager: none",
        "commands: {}",
        "verificationCommands:",
        "  - id: verify",
        "    argv:",
        "      - ./verify.sh",
        "permissions:",
        "  writablePaths:",
    ]
    lines.extend(f"    - {_yaml_scalar(path)}" for path in config["writable_paths"])
    lines.append("  protectedPaths:")
    lines.extend(f"    - {_yaml_scalar(path)}" for path in config["protected_paths"])
    lines.extend(
        [
            "limits:",
            f"  maxRepairAttempts: {config['limits']['maxRepairAttempts']}",
            f"  maxReviewAttempts: {config['limits']['maxReviewAttempts']}",
            f"  maxChangedFiles: {config['limits']['maxChangedFiles']}",
            f"  maxChangedLines: {config['limits']['maxChangedLines']}",
            f"  timeoutMinutes: {config['limits']['timeoutMinutes']}",
            "policy:",
            "  sandbox: workspace-write",
            "  directMainPush: false",
            "  forcePush: false",
            "  merge: human-review-required",
            "",
        ]
    )
    return "\n".join(lines)


def _agents_md_text():
    return "\n".join(
        [
            "# Agent Instructions",
            "",
            "## Project profile",
            "",
            "- Project type: Python",
            "- This repository is a newly bootstrapped product repository.",
            "- Use the repository-local `verify.sh` as the trusted verification entry point.",
            "",
            "## Required commands",
            "",
            "Use only commands defined in `.agent-kit.yml` for agent-kit automation:",
            "",
            "- `verify`: `./verify.sh`",
            "",
            "Do not invent additional install, test, build, or shell commands from Issue text.",
            "",
            "## Repository rules",
            "",
            "- Do not push directly to `main`.",
            "- Do not start product implementation during bootstrap or Fleet onboarding.",
            "- Do not mutate credentials, `.env` files, local virtual environments, runtime state, or generated run output.",
            "- Keep changes small and reviewable.",
            "- Merge requires human review.",
            "",
            "## Protected files",
            "",
            "The following path patterns are protected:",
            "",
            "- `.env*`",
            "- `.venv/**`",
            "- `.pytest_cache/**`",
            "- `runs/**`",
            "- `state/**`",
            "- `**/*.pem`",
            "- `**/*.key`",
            "",
            "## Definition of done",
            "",
            "- `./verify.sh` passes locally when feasible.",
            "- Changes stay within the Issue scope.",
            "- Protected paths and secrets remain untouched.",
            "",
            "## Configuration source",
            "",
            "- Canonical machine-readable settings: `.agent-kit.yml`",
            "",
        ]
    )


def _verify_sh_text():
    required = " ".join(SCAFFOLD_FILES)
    return f"""#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
cd "$ROOT_DIR"

fail() {{
  printf 'verify failed: %s\\n' "$1" >&2
  exit 1
}}

require_file() {{
  [ -f "$1" ] || fail "missing required file: $1"
  [ -s "$1" ] || fail "required file is empty: $1"
}}

for required in {required}; do
  require_file "$required"
done
"""


def _fleet_ready_scaffold_files(*, readme):
    return {
        "README.md": readme,
        ".gitignore": TRUSTED_GITIGNORE,
        ".agent-kit.yml": _agent_kit_preview(_agent_kit_config()),
        "AGENTS.md": _agents_md_text(),
        "verify.sh": _verify_sh_text(),
    }


def _validate_bootstrap_handoff(common_handoff):
    from scripts.common_handoff import CommonHandoffValidationError, validate_common_handoff

    try:
        payload = validate_common_handoff(common_handoff)
    except CommonHandoffValidationError as exc:
        raise BootstrapperError(str(exc)) from exc
    if payload.get("request_type") != "new-project":
        raise BootstrapperError("Project bootstrap requires request_type new-project")
    if payload.get("traceability", {}).get("request_type") != "new-project":
        raise BootstrapperError("traceability request_type must be new-project")
    _require_text("product_id", payload.get("product_id"))
    _require_text("source_candidate_id", payload["traceability"].get("source_candidate_id"))
    _require_text("implementation_phase", payload.get("implementation_phase"))
    _require_text("title", payload.get("title"))
    _require_text("objective", payload.get("objective"))
    return payload


def create_bootstrap_plan(
    common_handoff,
    *,
    trusted_root=TRUSTED_PROJECT_ROOT,
    local_path_override=None,
    repository_exists=False,
):
    payload = _validate_bootstrap_handoff(common_handoff)
    repository_name = normalize_repository_name(payload.get("repository_intent") or payload["product_id"])
    intended_path = _resolve_local_path(repository_name, trusted_root, local_path_override=local_path_override)
    config = _agent_kit_config()
    return {
        "schema_version": 1,
        "source_system": payload["source_system"],
        "request_type": payload["request_type"],
        "work_item_id": payload["work_item_id"],
        "source_run": payload["source_run"],
        "product_id": payload["product_id"],
        "source_candidate_id": payload["traceability"]["source_candidate_id"],
        "product_title": payload["title"],
        "product_objective": payload["objective"],
        "implementation_phase": payload["implementation_phase"],
        "repository_intent": payload.get("repository_intent"),
        "normalized_repository_name": repository_name,
        "trusted_project_root": str(Path(trusted_root).resolve(strict=False)),
        "intended_local_path": str(intended_path),
        "bootstrap_states": list(BOOTSTRAP_STATES),
        "human_approval_state": "PENDING_HUMAN_REPOSITORY_APPROVAL",
        "bootstrap_state": "PENDING_HUMAN_REPOSITORY_APPROVAL",
        "scaffold_files": list(SCAFFOLD_FILES),
        "readme_preview": _readme_preview(payload),
        "agent_kit_config": config,
        "agent_kit_config_preview": _agent_kit_preview(config),
        "fleet_onboarding_plan": {
            "repository_created_state": "REPOSITORY_CREATED",
            "after_scaffold_state": "FLEET_DISCOVERY_PENDING",
            "onboarding_state": "FLEET_ONBOARDING_PENDING",
            "active_authorization": False,
            "authorization_source": "koki-agent-kit Fleet ACTIVE state only",
        },
        "initial_issue": {
            "eligible": False,
            "blocked_reason": "Fleet ACTIVE authorization is required before creating the initial implementation Issue.",
            "next_boundary": "Wait for koki-agent-kit Fleet ACTIVE, then use the Common Handoff / GitHub Issue boundary with human confirmation.",
        },
        "traceability": dict(payload["traceability"]),
        "mutation_flags": {
            "github_repository_created": False,
            "local_directory_created": False,
            "scaffold_written": False,
            "fleet_state_altered": False,
            "initial_issue_created": False,
        },
        "safety": {
            "repository_exists": bool(repository_exists),
            "dry_run_only": True,
        },
    }


def _require_plan(plan):
    if not isinstance(plan, dict):
        raise BootstrapperError("bootstrap plan is required")
    if plan.get("request_type") != "new-project":
        raise BootstrapperError("live bootstrap trial requires a new-project bootstrap plan")
    _require_text("work_item_id", plan.get("work_item_id"))
    _require_text("source_run", plan.get("source_run"))
    _require_text("source_candidate_id", plan.get("source_candidate_id"))
    _require_text("normalized_repository_name", plan.get("normalized_repository_name"))
    _require_text("trusted_project_root", plan.get("trusted_project_root"))
    _require_text("intended_local_path", plan.get("intended_local_path"))
    return plan


def _repository_identity_from_plan(plan):
    intent = _require_text("repository_intent", plan.get("repository_intent") or plan["normalized_repository_name"])
    if "/" in intent:
        owner, name = intent.split("/", 1)
    else:
        owner, name = "kyamada1928", intent
    owner = _require_text("repository owner", owner)
    name = normalize_repository_name(name)
    if name != plan["normalized_repository_name"]:
        raise BootstrapperError("repository identity differs from approved plan")
    if not REPOSITORY_NAME_RE.fullmatch(owner) or owner in {".", ".."} or SHELL_META_RE.search(owner):
        raise BootstrapperError("repository owner must use safe GitHub-compatible characters")
    return {
        "owner": owner,
        "name": name,
        "full_name": f"{owner}/{name}",
        "html_url": f"https://github.com/{owner}/{name}",
    }


def prepare_live_bootstrap_trial(plan, *, trial_id, live_work_item_id):
    plan = _require_plan(plan)
    repository = _repository_identity_from_plan(plan)
    return {
        "schema_version": 1,
        "trial_id": _require_text("trial_id", trial_id),
        "current_state": "PENDING_HUMAN_REPOSITORY_APPROVAL",
        "states": list(BOOTSTRAP_STATES),
        "source_candidate_identity": plan["source_candidate_id"],
        "source_run": plan["source_run"],
        "common_handoff_work_item": plan["work_item_id"],
        "live_bootstrap_work_item": _require_text("live_work_item_id", live_work_item_id),
        "approved_repository_identity": None,
        "planned_repository_identity": repository,
        "intended_local_path": plan["intended_local_path"],
        "trusted_project_root": plan["trusted_project_root"],
        "human_repository_approval": None,
        "github_repository_identity": None,
        "scaffold_status": None,
        "fleet_discovery": None,
        "fleet_onboarding": None,
        "observed_fleet_status": None,
        "initial_issue_eligibility": {
            "eligible": False,
            "blocked_reason": "Fleet ACTIVE authorization is required before creating the initial implementation Issue.",
        },
        "initial_issue_identity": None,
        "safety": {
            "github_repository_exists": bool(plan.get("safety", {}).get("repository_exists")),
            "github_repository_created": False,
            "local_directory_created": False,
            "scaffold_written": False,
            "fleet_state_altered": False,
            "initial_issue_created": False,
        },
        "blocker_reason": None,
        "traceability": {
            "source_candidate": plan["source_candidate_id"],
            "source_run": plan["source_run"],
            "original_handoff_work_item": plan["work_item_id"],
            "live_bootstrap_work_item": _require_text("live_work_item_id", live_work_item_id),
        },
        "scaffold_files": _fleet_ready_scaffold_files(readme=plan["readme_preview"]),
    }


def approve_repository_creation(trial, *, approved_by, approval_id):
    trial = dict(trial)
    if trial.get("current_state") != "PENDING_HUMAN_REPOSITORY_APPROVAL":
        raise BootstrapperError("human repository approval requires pending repository approval state")
    approval = {
        "approved_by": _require_text("approved_by", approved_by),
        "approval_id": _require_text("approval_id", approval_id),
        "approval_source": "explicit_operator_confirmation",
    }
    trial["human_repository_approval"] = approval
    trial["approved_repository_identity"] = dict(trial["planned_repository_identity"])
    trial["current_state"] = "APPROVED"
    return trial


def _require_approved_trial(trial):
    if not trial.get("human_repository_approval") or trial.get("current_state") != "APPROVED":
        raise BootstrapperError("explicit human repository approval is required before mutation")
    approved = trial.get("approved_repository_identity")
    if not approved:
        raise BootstrapperError("approved repository identity is required")
    if trial.get("github_repository_identity"):
        raise BootstrapperError("trial artifact already records a created repository")
    if trial.get("safety", {}).get("github_repository_exists"):
        raise BootstrapperError("GitHub repository already exists")
    return approved


def _normalize_returned_repository(identity):
    if not isinstance(identity, dict):
        raise BootstrapperError("repository creator must return repository identity")
    full_name = _require_text("returned repository full_name", identity.get("full_name"))
    if "/" not in full_name:
        raise BootstrapperError("returned repository identity is invalid")
    owner, name = full_name.split("/", 1)
    html_url = _require_text("returned repository url", identity.get("html_url"))
    return {"owner": owner, "name": name, "full_name": full_name, "html_url": html_url}


def create_github_repository(trial, *, creator):
    approved = _require_approved_trial(trial)
    returned = _normalize_returned_repository(creator(approved["owner"], approved["name"]))
    if returned["full_name"] != approved["full_name"] or returned["html_url"] != approved["html_url"]:
        raise BootstrapperError("returned repository identity does not match approved repository")
    updated = dict(trial)
    updated["github_repository_identity"] = returned
    updated["current_state"] = "REPOSITORY_CREATED"
    updated["safety"] = dict(trial["safety"])
    updated["safety"]["github_repository_created"] = True
    return updated


def _ensure_scaffold_path_allowed(trial):
    root = Path(_require_text("trusted_project_root", trial.get("trusted_project_root"))).resolve(strict=False)
    intended = Path(_require_text("intended_local_path", trial.get("intended_local_path"))).resolve(strict=False)
    if intended == root or root not in intended.parents:
        raise BootstrapperError("local scaffold path must stay within the trusted project root")
    if intended.exists():
        raise BootstrapperError("local directory already exists; preserve for human inspection")
    return intended


def create_local_scaffold(trial, *, writer):
    intended = _ensure_scaffold_path_allowed(trial)
    provided = dict(trial.get("scaffold_files") or {})
    if sorted(provided) != sorted(SCAFFOLD_FILES):
        raise BootstrapperError("local scaffold files must match trusted template")
    files = _fleet_ready_scaffold_files(readme=provided.get("README.md") or "")
    writer(intended, files)
    updated = dict(trial)
    updated["current_state"] = "LOCAL_SCAFFOLD_CREATED"
    updated["scaffold_status"] = {"written": True, "path": str(intended), "files": sorted(files)}
    updated["safety"] = dict(trial["safety"])
    updated["safety"]["local_directory_created"] = True
    updated["safety"]["scaffold_written"] = True
    return updated


def _split_full_repository(repository):
    repository = _require_text("repository", repository)
    if repository.count("/") != 1:
        raise BootstrapperError("repository identity must be owner/name")
    owner, name = repository.split("/", 1)
    owner = _require_text("repository owner", owner)
    name = normalize_repository_name(name)
    if not REPOSITORY_NAME_RE.fullmatch(owner) or SHELL_META_RE.search(owner):
        raise BootstrapperError("repository owner must use safe GitHub-compatible characters")
    return owner, name


def _collect_candidate_ids(trial):
    values = []
    for key in ("source_candidate_id", "source_candidate_identity"):
        text = _string(trial.get(key))
        if text:
            values.append(text)
    trace = trial.get("traceability")
    if isinstance(trace, dict):
        for key in ("source_candidate", "source_candidate_id"):
            text = _string(trace.get(key))
            if text:
                values.append(text)
    return values


def _require_operator_candidate_id(trial):
    values = _collect_candidate_ids(trial)
    if not values:
        raise BootstrapperError("source candidate is required")
    unique = sorted(set(values))
    if len(unique) > 1:
        raise BootstrapperError("source candidate identity mismatch")
    return unique[0]


def _require_operator_common_handoff_work_item(trial):
    plan = trial.get("bootstrap_plan") if isinstance(trial.get("bootstrap_plan"), dict) else None
    nested = None
    if plan is not None and "common_handoff_work_item" in plan:
        nested = plan.get("common_handoff_work_item")
        if not isinstance(nested, str) or not nested.strip():
            raise BootstrapperError("Common Handoff work item is required")
        nested = nested.strip()

    top = None
    if "common_handoff_work_item" in trial:
        top = trial.get("common_handoff_work_item")
        if not isinstance(top, str) or not top.strip():
            raise BootstrapperError("Common Handoff work item is required")
        top = top.strip()

    if top and nested and top != nested:
        raise BootstrapperError("Common Handoff work item artifact inconsistency")
    work_item = nested or top
    if not work_item:
        raise BootstrapperError("Common Handoff work item is required")
    return work_item


def _planned_repository_full_name(trial):
    plan = trial.get("bootstrap_plan") if isinstance(trial.get("bootstrap_plan"), dict) else None
    if plan and plan.get("repository_owner") and plan.get("repository_slug"):
        owner = _require_text("repository_owner", plan.get("repository_owner"))
        slug = normalize_repository_name(plan.get("repository_slug"))
        return f"{owner}/{slug}"

    for key in ("planned_repository_identity", "approved_repository_identity"):
        identity = trial.get(key)
        if isinstance(identity, dict):
            full_name = _string(identity.get("full_name"))
            if full_name:
                return full_name
            owner = _string(identity.get("owner"))
            name = _string(identity.get("name"))
            if owner and name:
                return f"{owner}/{normalize_repository_name(name)}"

    proposed = _string(trial.get("proposed_github_repository"))
    if proposed:
        return proposed
    raise BootstrapperError("bootstrap plan repository identity is required")


def _planned_local_path(trial):
    plan = trial.get("bootstrap_plan") if isinstance(trial.get("bootstrap_plan"), dict) else None
    plan_path = _string(plan.get("intended_local_path")) if plan else ""
    trial_path = _string(trial.get("intended_local_path"))
    if plan_path and trial_path and plan_path != trial_path:
        raise BootstrapperError("bootstrap plan local path does not match trial")
    planned = plan_path or trial_path
    if not planned:
        raise BootstrapperError("planned local path is required")
    return planned


def _require_explicit_repository_approval(trial):
    approval = trial.get("human_repository_approval")
    if not isinstance(approval, dict):
        raise BootstrapperError("explicit human repository approval is required before mutation")

    # Legacy RDT-era approval shape.
    if approval.get("approved") is True and approval.get("observed") is True:
        approved_identity = approval.get("approved_identity")
        if not isinstance(approved_identity, dict):
            raise BootstrapperError("approved repository identity is required")
        repository = _string(approved_identity.get("repository") or approved_identity.get("full_name"))
        local_path = _string(approved_identity.get("local_path"))
        if not repository or not local_path:
            raise BootstrapperError("approved repository identity is required")
        return {"repository": repository, "local_path": local_path}

    # Canonical generic approval shape from approve_repository_creation().
    approval_id = _string(approval.get("approval_id"))
    approved_by = _string(approval.get("approved_by"))
    approval_source = _string(approval.get("approval_source"))
    if not approval_id or not approved_by:
        raise BootstrapperError("explicit human repository approval is required before mutation")
    if approval_source and approval_source != "explicit_operator_confirmation":
        raise BootstrapperError("explicit human repository approval is required before mutation")

    approved = trial.get("approved_repository_identity")
    if not isinstance(approved, dict):
        raise BootstrapperError("approved repository identity is required")
    repository = _string(approved.get("full_name"))
    if not repository:
        owner = _string(approved.get("owner"))
        name = _string(approved.get("name"))
        if owner and name:
            repository = f"{owner}/{normalize_repository_name(name)}"
    local_path = _string(trial.get("intended_local_path"))
    if not repository or not local_path:
        raise BootstrapperError("approved repository identity is required")
    return {"repository": repository, "local_path": local_path}


def _require_operator_preflight(trial, *, github_repository_exists, local_path_exists):
    if not isinstance(trial, dict):
        raise BootstrapperError("trial artifact is required")
    if trial.get("current_state") not in {"APPROVED", "BLOCKED"}:
        raise BootstrapperError("trial state must be BLOCKED or APPROVED before live bootstrap")
    _require_text("trial_id", trial.get("trial_id"))
    _require_operator_candidate_id(trial)
    _require_operator_common_handoff_work_item(trial)
    if trial.get("github_repository_identity") or trial.get("external_mutation_flags", {}).get("github_repository_created"):
        raise BootstrapperError("trial already records successful repository creation")

    approved_identity = _require_explicit_repository_approval(trial)
    planned_repository = _planned_repository_full_name(trial)
    proposed = _string(trial.get("proposed_github_repository"))
    if proposed and proposed != planned_repository:
        raise BootstrapperError("bootstrap plan repository identity does not match expected trial")
    if approved_identity.get("repository") != planned_repository:
        raise BootstrapperError("approved repository identity matches bootstrap plan: false")

    planned_path = _planned_local_path(trial)
    if approved_identity.get("local_path") != planned_path:
        raise BootstrapperError("approved local path matches bootstrap plan: false")

    owner, name = _split_full_repository(planned_repository)
    intended = Path(planned_path)
    if github_repository_exists(owner, name):
        raise BootstrapperError("GitHub repository already exists")
    if local_path_exists(intended):
        raise BootstrapperError("local target directory already exists")
    return owner, name, intended


def _trusted_scaffold_files(trial):
    provided = trial.get("scaffold_files")
    if isinstance(provided, dict) and isinstance(provided.get("README.md"), str) and provided.get("README.md").strip():
        readme = provided["README.md"]
        if "PENDING_HUMAN_REPOSITORY_APPROVAL" in readme:
            readme = readme.replace("PENDING_HUMAN_REPOSITORY_APPROVAL", "FLEET_DISCOVERY_PENDING")
        return _fleet_ready_scaffold_files(readme=readme)

    candidate = _require_operator_candidate_id(trial)
    repository = _planned_repository_full_name(trial)
    _, repository_name = _split_full_repository(repository)
    title = _string(trial.get("product_title")) or repository_name
    readme = "\n".join(
        [
            f"# {title}",
            "",
            "Trusted minimal bootstrap scaffold for an approved new-project live bootstrap.",
            "",
            "## Bootstrap",
            "",
            f"- Product ID: {repository_name}",
            f"- Source candidate: {candidate}",
            "- Implementation phase: controlled bootstrap MVP",
            "- Bootstrap status: FLEET_DISCOVERY_PENDING",
            "",
        ]
    )
    return _fleet_ready_scaffold_files(readme=readme)


def run_live_bootstrap(
    trial,
    *,
    github_repository_exists,
    create_repository,
    local_path_exists,
    write_scaffold,
    bootstrap_git,
    write_trial,
):
    owner, name, intended = _require_operator_preflight(
        trial,
        github_repository_exists=github_repository_exists,
        local_path_exists=local_path_exists,
    )
    repository_url = f"https://github.com/{owner}/{name}"
    created = _normalize_returned_repository(create_repository(owner, name))
    if created["full_name"] != f"{owner}/{name}" or created["html_url"] != repository_url:
        raise BootstrapperError("returned repository identity does not match approved repository")

    updated = dict(trial)
    updated["github_repository_identity"] = created
    updated["current_state"] = "REPOSITORY_CREATED"
    updated["external_mutation_flags"] = dict(trial.get("external_mutation_flags", {}))
    updated["external_mutation_flags"]["github_repository_created"] = True
    updated["blocker_reason"] = None
    write_trial(updated)

    files = _trusted_scaffold_files(updated)
    write_scaffold(intended, files)
    git_evidence = bootstrap_git(intended, repository_url)
    if not isinstance(git_evidence, dict):
        raise BootstrapperError("git bootstrap must return observed evidence")
    commit_sha = _require_text("bootstrap commit SHA", git_evidence.get("commit_sha"))
    origin_identity = _require_text("origin identity", git_evidence.get("origin_identity"))
    if origin_identity != repository_url:
        raise BootstrapperError("origin identity does not match approved repository URL")

    updated["current_state"] = "FLEET_DISCOVERY_PENDING"
    updated["local_repository_scaffold"] = "created"
    updated["fleet_status"] = "not_observed / not_active"
    updated["fleet_discovery"] = "pending_supported_koki_agent_kit_discovery"
    updated["initial_implementation_issue_eligible"] = False
    updated["external_mutation_flags"]["local_directory_created"] = True
    updated["external_mutation_flags"]["scaffold_written"] = True
    updated["external_mutation_flags"]["fleet_active_inferred"] = False
    updated["external_mutation_flags"]["initial_issue_created"] = False
    updated["m7_3b_attempt"] = dict(trial.get("m7_3b_attempt", {}))
    updated["m7_3b_attempt"].update(
        {
            "github_repository_creation": "created",
            "local_scaffold_creation": "created",
            "bootstrap_commit_sha": commit_sha,
            "origin_identity": origin_identity,
            "repository_url": repository_url,
            "bootstrap_commit_pushed": True,
            "remote_main": git_evidence.get("remote_main"),
            "fleet_discovery": "pending_supported_koki_agent_kit_discovery",
            "initial_issue_created": False,
            "initial_issue_eligibility": False,
            "product_implementation_started": False,
            "result": "FLEET_DISCOVERY_PENDING",
        }
    )
    write_trial(updated)
    return updated


def live_github_repository_exists(owner, name):
    completed = subprocess.run(
        ["gh", "repo", "view", f"{owner}/{name}", "--json", "nameWithOwner"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if completed.returncode == 0:
        return True
    if completed.returncode == 1:
        return False
    raise BootstrapperError("GitHub repository existence check failed")


def live_create_github_repository(owner, name):
    subprocess.run(
        ["gh", "repo", "create", f"{owner}/{name}", "--private"],
        check=True,
    )
    completed = subprocess.run(
        ["gh", "repo", "view", f"{owner}/{name}", "--json", "nameWithOwner,url"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    )
    payload = json.loads(completed.stdout)
    return {"full_name": payload["nameWithOwner"], "html_url": payload["url"]}


def live_write_scaffold(path, files):
    path.mkdir()
    for filename, content in files.items():
        dest = path / filename
        dest.write_text(content, encoding="utf-8")
        if filename == "verify.sh":
            dest.chmod(dest.stat().st_mode | 0o111)


def live_bootstrap_git(path, repository_url):
    commands = [
        ["git", "init"],
        ["git", "checkout", "-b", "main"],
        ["git", "add", *SCAFFOLD_FILES],
        ["git", "commit", "-m", "Initial bootstrap scaffold"],
        ["git", "remote", "add", "origin", repository_url],
        ["git", "push", "-u", "origin", "main"],
        ["git", "remote", "set-head", "origin", "main"],
    ]
    for command in commands:
        subprocess.run(command, cwd=path, check=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, text=True, stdout=subprocess.PIPE)
    remote = subprocess.run(["git", "remote", "get-url", "origin"], cwd=path, check=True, text=True, stdout=subprocess.PIPE)
    remote_main = subprocess.run(["git", "ls-remote", "origin", "refs/heads/main"], cwd=path, check=True, text=True, stdout=subprocess.PIPE)
    remote_sha = remote_main.stdout.split()[0] if remote_main.stdout.split() else ""
    if remote_sha != commit.stdout.strip():
        raise BootstrapperError("remote main does not match bootstrap commit")
    origin_head = subprocess.run(
        ["git", "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"],
        cwd=path,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    ).stdout.strip()
    if origin_head != "origin/main":
        raise BootstrapperError("canonical origin/HEAD is not origin/main")
    return {
        "commit_sha": commit.stdout.strip(),
        "origin_identity": remote.stdout.strip(),
        "remote_main": remote_sha,
        "origin_head": origin_head,
    }


def _write_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render a deterministic new-project bootstrap dry-run plan.")
    parser.add_argument("input", help="Path to Common Handoff JSON.")
    parser.add_argument("--output", help="Write bootstrap plan JSON to this path.")
    parser.add_argument("--trusted-root", default=str(TRUSTED_PROJECT_ROOT), help="Trusted local project root.")
    parser.add_argument("--local-path", help="Optional relative local project path under the trusted root.")
    args = parser.parse_args(argv)

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    plan = create_bootstrap_plan(payload, trusted_root=Path(args.trusted_root), local_path_override=args.local_path)
    if args.output:
        _write_json(args.output, plan)
    else:
        print(json.dumps(plan, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
