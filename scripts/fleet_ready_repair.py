import re
import stat
import subprocess
from pathlib import Path

from scripts.project_bootstrapper import (
    M7_OPERATOR_LOCAL_PATH,
    M7_OPERATOR_REPOSITORY,
    _agent_kit_config,
    _agent_kit_preview,
    _agents_md_text,
    _verify_sh_text,
)

ROOT = Path(__file__).resolve().parents[1]
PLAN_ID = "M7-3C-RETURN-DEADLINE-THEATER-FLEET-READY-REPAIR"
REPAIR_BRANCH = "chore/fleet-ready-bootstrap-repair"
APPROVED_TARGET = {
    "bootstrap_commit": "f8d8438ccd85725287a872d26b9f8fdd7236c2d4",
    "local_path": M7_OPERATOR_LOCAL_PATH,
    "origin": "https://github.com/kyamada1928/return-deadline-theater",
    "repository": M7_OPERATOR_REPOSITORY,
}
HISTORICAL_TRACKED_FILES = ("README.md", ".gitignore", ".agent-kit.yml")
REPAIR_FILES = ("AGENTS.md", ".agent-kit.yml", "verify.sh")
MUST_BE_ABSENT = ("AGENTS.md", "verify.sh")
REQUIRED_OUT_OF_SCOPE = {
    "lifecycle labels",
    "Fleet registry mutation",
    "ACTIVE authorization",
    "implementation Issue",
    "agent:ready",
    "product implementation",
    "git reset",
    "git clean",
    "git stash",
}
YAML_ALIAS_UNQUOTED = re.compile(r"^\s*-\s+\*(?![\s\"'])")


class RepairBlocked(ValueError):
    pass


def _normalize_origin(value):
    text = str(value).strip()
    if text.endswith(".git") and not text.endswith("/.git"):
        if not Path(text).exists():
            text = text[:-4]
    return text.rstrip("/")


def _assert_safe_git(args):
    if not args:
        raise RepairBlocked("git command is required")
    verb = args[0]
    if verb in {"reset", "clean", "stash"}:
        raise RepairBlocked(f"git {verb} is forbidden")
    if verb == "push" and ("--force" in args or "-f" in args or "--force-with-lease" in args):
        raise RepairBlocked("force push is forbidden")
    if verb == "push" and "main" in args:
        raise RepairBlocked("direct main push is forbidden")


def default_git(args, cwd, check=True):
    _assert_safe_git(args)
    command = ["git"]
    if args and args[0] == "commit":
        command.extend(
            [
                "-c",
                "user.name=idea-foundry-repair",
                "-c",
                "user.email=idea-foundry-repair@example.invalid",
            ]
        )
    command.extend(args)
    completed = subprocess.run(command, cwd=cwd, check=False, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RepairBlocked(detail or f"git {' '.join(args)} failed")
    return completed


def _guarded_git(git):
    def call(args, cwd, check=True):
        _assert_safe_git(args)
        return git(args, cwd, check=check)

    return call


def planned_repair_mutations():
    return [
        {"action": "add", "path": "AGENTS.md"},
        {"action": "replace", "path": ".agent-kit.yml"},
        {"action": "add", "executable": True, "path": "verify.sh"},
        {"action": "canonicalize", "expected": "origin/main", "path": "refs/remotes/origin/HEAD"},
    ]


def trusted_repair_files():
    return {
        "AGENTS.md": _agents_md_text(),
        ".agent-kit.yml": _agent_kit_preview(_agent_kit_config()),
        "verify.sh": _verify_sh_text(),
    }


def validate_repair_plan(plan, expected_target=None):
    expected_target = expected_target or APPROVED_TARGET
    if not isinstance(plan, dict):
        raise RepairBlocked("repair plan is required")
    if plan.get("schema_version") != 1:
        raise RepairBlocked("repair plan schema_version is invalid")
    if plan.get("plan_id") != PLAN_ID:
        raise RepairBlocked("repair plan_id is invalid")
    if plan.get("status") != "PREPARED_NOT_EXECUTED":
        raise RepairBlocked("repair plan is not in PREPARED_NOT_EXECUTED status")
    if plan.get("rewrite_historical_evidence") is not False:
        raise RepairBlocked("repair plan must not rewrite historical evidence")
    target = plan.get("target")
    if not isinstance(target, dict):
        raise RepairBlocked("repair plan target is required")
    for key, expected in expected_target.items():
        if target.get(key) != expected:
            if key == "repository":
                raise RepairBlocked("repository identity does not match the approved trial")
            if key == "origin":
                raise RepairBlocked("origin does not match the approved GitHub repository")
            if key == "local_path":
                raise RepairBlocked("local path does not match the approved trial repository")
            if key == "bootstrap_commit":
                raise RepairBlocked("bootstrap commit does not match the approved trial")
            raise RepairBlocked(f"repair plan target {key} is invalid")
    intended = plan.get("intended_changes")
    if not isinstance(intended, list):
        raise RepairBlocked("intended_changes are required")
    paths = {item.get("path") for item in intended if isinstance(item, dict)}
    if paths != {"AGENTS.md", ".agent-kit.yml", "verify.sh", "refs/remotes/origin/HEAD"}:
        raise RepairBlocked("prepared repair plan does not match the current trusted bootstrap contract")
    for item in intended:
        if item.get("path") == "refs/remotes/origin/HEAD":
            if item.get("expected") != "refs/remotes/origin/HEAD -> origin/main":
                raise RepairBlocked("origin/HEAD expected result is not origin/main")
            continue
        if item.get("source") != "trusted_bootstrapper_template":
            raise RepairBlocked("prepared repair plan does not match the current trusted bootstrap contract")
    missing_scope = REQUIRED_OUT_OF_SCOPE.difference(plan.get("out_of_scope") or [])
    if missing_scope:
        raise RepairBlocked("repair plan out_of_scope is incomplete")
    safety = plan.get("safety") or {}
    if safety.get("avoid_reset_clean_stash") is not True:
        raise RepairBlocked("repair plan must forbid reset/clean/stash")
    if safety.get("explicit_operator_execution_required") is not True:
        raise RepairBlocked("repair plan must require explicit operator execution")
    files = trusted_repair_files()
    if set(files) != set(REPAIR_FILES):
        raise RepairBlocked("prepared repair plan does not match the current trusted bootstrap contract")
    if not files["AGENTS.md"].strip():
        raise RepairBlocked("trusted AGENTS.md template is empty")
    return True


def _preflight(plan, repo, git, approved):
    validate_repair_plan(plan, expected_target=approved)
    repo = Path(repo)
    approved_path = Path(approved["local_path"])
    if repo.is_symlink() or approved_path.is_symlink():
        raise RepairBlocked("local path does not match the approved trial repository")
    if repo.resolve() != approved_path.resolve():
        raise RepairBlocked("local path does not match the approved trial repository")
    if not repo.is_dir():
        raise RepairBlocked("approved local path is unavailable")
    git_dir = git(["rev-parse", "--is-inside-work-tree"], cwd=repo, check=False)
    if git_dir.returncode != 0 or git_dir.stdout.strip() != "true":
        raise RepairBlocked("local path does not match the approved trial repository")

    origin = git(["remote", "get-url", "origin"], cwd=repo).stdout.strip()
    if _normalize_origin(origin) != _normalize_origin(approved["origin"]):
        raise RepairBlocked("origin does not match the approved GitHub repository")

    branch = git(["branch", "--show-current"], cwd=repo).stdout.strip()
    if branch != "main":
        raise RepairBlocked("current branch is not main")

    ancestry = git(["merge-base", "--is-ancestor", approved["bootstrap_commit"], "HEAD"], cwd=repo, check=False)
    if ancestry.returncode != 0:
        raise RepairBlocked("bootstrap commit is not in current HEAD ancestry")

    dirty = git(["status", "--porcelain"], cwd=repo).stdout.strip()
    if dirty:
        raise RepairBlocked("working tree is dirty")

    for relative in HISTORICAL_TRACKED_FILES:
        expected = git(["show", f"{approved['bootstrap_commit']}:{relative}"], cwd=repo).stdout
        actual = (repo / relative).read_text(encoding="utf-8")
        if actual != expected:
            raise RepairBlocked(f"unexpected modification of {relative}")
        head = git(["show", f"HEAD:{relative}"], cwd=repo).stdout
        if head != expected:
            raise RepairBlocked(f"unexpected modification of {relative}")

    for relative in MUST_BE_ABSENT:
        if (repo / relative).exists():
            raise RepairBlocked(f"unexpected modification of {relative}")

    origin_head = git(["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"], cwd=repo, check=False)
    if origin_head.returncode == 0 and origin_head.stdout.strip() not in {"", "origin/main"}:
        if origin_head.stdout.strip() != "origin/main":
            raise RepairBlocked("unexpected origin/HEAD")
    existing_branch = git(["show-ref", "--verify", "--quiet", f"refs/heads/{REPAIR_BRANCH}"], cwd=repo, check=False)
    if existing_branch.returncode == 0:
        raise RepairBlocked(f"repair branch {REPAIR_BRANCH} already exists")
    return repo


def _validate_repaired_tree(repo):
    agents = repo / "AGENTS.md"
    if not agents.is_file() or not agents.read_text(encoding="utf-8").strip():
        raise RepairBlocked("AGENTS.md is missing or empty")
    yml = (repo / ".agent-kit.yml").read_text(encoding="utf-8")
    if yml != trusted_repair_files()[".agent-kit.yml"]:
        raise RepairBlocked(".agent-kit.yml does not match the trusted Fleet-ready template")
    if "packageManager: none" not in yml or "writablePaths:" not in yml or "limits:" not in yml:
        raise RepairBlocked(".agent-kit.yml is not doctor-valid")
    if "    argv:" not in yml or "      - ./verify.sh" not in yml:
        raise RepairBlocked("verificationCommands must use argv arrays")
    for line in yml.splitlines():
        if YAML_ALIAS_UNQUOTED.search(line):
            raise RepairBlocked(".agent-kit.yml contains unquoted YAML alias scalars")
    verify = repo / "verify.sh"
    if not verify.is_file() or verify.read_text(encoding="utf-8") != trusted_repair_files()["verify.sh"]:
        raise RepairBlocked("verify.sh does not match the trusted template")
    if (verify.stat().st_mode & stat.S_IXUSR) == 0:
        raise RepairBlocked("verify.sh is not executable")
    return True


def run_fleet_ready_repair(
    plan,
    *,
    approved=None,
    execute=False,
    git=default_git,
    push=False,
    gh=None,
    mutate_fleet_registry=None,
    create_issue=None,
    create_label=None,
    run_verify=None,
):
    del gh, mutate_fleet_registry, create_issue, create_label
    approved = approved or APPROVED_TARGET
    git = _guarded_git(git)
    repo = _preflight(plan, approved["local_path"], git, approved)
    main_sha = git(["rev-parse", "main"], cwd=repo).stdout.strip()
    if not execute:
        return {
            "result": "DRY_RUN_PREFLIGHT_PASSED",
            "repair_branch": REPAIR_BRANCH,
            "planned_mutations": planned_repair_mutations(),
            "labels_mutated": False,
            "issues_created": False,
            "fleet_registry_mutated": False,
            "agent_ready_added": False,
            "main_updated": False,
        }

    git(["switch", "-c", REPAIR_BRANCH], cwd=repo)
    files = trusted_repair_files()
    for relative, content in files.items():
        dest = repo / relative
        dest.write_text(content, encoding="utf-8")
        if relative == "verify.sh":
            dest.chmod(dest.stat().st_mode | 0o111)

    origin_head = git(["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"], cwd=repo, check=False)
    if origin_head.returncode != 0 or not origin_head.stdout.strip():
        git(["symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"], cwd=repo)
    elif origin_head.stdout.strip() != "origin/main":
        raise RepairBlocked("unexpected origin/HEAD")

    verify = run_verify or (lambda path: subprocess.run(["./verify.sh"], cwd=path, check=False, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
    verified = verify(repo)
    if getattr(verified, "returncode", 1) != 0:
        raise RepairBlocked("consumer verify.sh failed")
    _validate_repaired_tree(repo)

    git(["add", *REPAIR_FILES], cwd=repo)
    git(["commit", "-m", "fix: apply Fleet-ready scaffold repair"], cwd=repo)
    if push:
        git(["push", "-u", "origin", "HEAD"], cwd=repo)

    after_main = git(["rev-parse", "main"], cwd=repo).stdout.strip()
    return {
        "result": "REPAIR_BRANCH_PUSHED" if push else "REPAIR_COMMITTED",
        "repair_branch": REPAIR_BRANCH,
        "labels_mutated": False,
        "issues_created": False,
        "fleet_registry_mutated": False,
        "agent_ready_added": False,
        "main_updated": after_main != main_sha,
    }
