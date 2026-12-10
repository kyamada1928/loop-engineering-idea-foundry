"""Operator-only Fleet-ready repair for the existing M7 trial repository.

These tests never mutate /Users/example/workplaces/return-deadline-theater.
"""

from __future__ import annotations

import json
import re
import stat
import subprocess
from pathlib import Path

import pytest

from scripts.project_bootstrapper import _agent_kit_preview, _agent_kit_config, _agents_md_text, _verify_sh_text

ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "docs" / "m7-3c-return-deadline-theater-fleet-ready-repair-plan.json"
REAL_CONSUMER = Path("/Users/example/workplaces/return-deadline-theater")
YAML_ALIAS_UNQUOTED = re.compile(r"^\s*-\s+\*(?![\s\"'])")

HISTORICAL_AGENT_KIT = """schemaVersion: 1
agentKitVersion: trusted-template
project:
  type: python
commands: {}
verificationCommands:
  - id: verify
    argv:
      - ./verify.sh
permissions:
  protectedPaths:
    - .env*
    - .venv/**
    - .pytest_cache/**
    - runs/**
    - state/**
    - **/*.pem
    - **/*.key
policy:
  sandbox: workspace-write
  directMainPush: false
  forcePush: false
  merge: human-review-required
"""

HISTORICAL_README = """# Return Deadline Theater

Trusted minimal bootstrap scaffold for the M7 operator live bootstrap trial.

## Bootstrap

- Product ID: return-deadline-theater
- Source candidate: IDEA-2026-003
- Implementation phase: controlled bootstrap MVP
- Bootstrap status: FLEET_DISCOVERY_PENDING
"""

HISTORICAL_GITIGNORE = ".venv/\n__pycache__/\n.pytest_cache/\nruns/\nstate/\n"

GIT_IDENTITY = ["-c", "user.name=idea-foundry-test", "-c", "user.email=idea-foundry-test@example.invalid"]


def _git(path, *args, check=True):
    return subprocess.run(
        ["git", *GIT_IDENTITY, *args],
        cwd=path,
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _fingerprint(path):
    if not path.exists():
        return None
    status = subprocess.check_output(["git", "status", "--porcelain=v1"], cwd=path, text=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()
    names = subprocess.check_output(["git", "ls-files"], cwd=path, text=True)
    return (head, status, names)


@pytest.fixture(autouse=True)
def never_touch_real_consumer():
    before = _fingerprint(REAL_CONSUMER)
    yield
    assert _fingerprint(REAL_CONSUMER) == before


def _load_plan():
    return json.loads(PLAN_PATH.read_text(encoding="utf-8"))


def _historical_repo(tmp_path, *, origin="https://github.com/kyamada1928/return-deadline-theater"):
    remote = tmp_path / "origin.git"
    repo = tmp_path / "return-deadline-theater"
    _git(tmp_path, "init", "--bare", str(remote))
    repo.mkdir()
    (repo / "README.md").write_text(HISTORICAL_README, encoding="utf-8")
    (repo / ".gitignore").write_text(HISTORICAL_GITIGNORE, encoding="utf-8")
    (repo / ".agent-kit.yml").write_text(HISTORICAL_AGENT_KIT, encoding="utf-8")
    _git(repo, "init")
    _git(repo, "checkout", "-b", "main")
    _git(repo, "add", "README.md", ".gitignore", ".agent-kit.yml")
    _git(repo, "commit", "-m", "Initial bootstrap scaffold")
    _git(repo, "remote", "add", "origin", str(remote) if origin.startswith("/") else origin)
    if not origin.startswith("/"):
        _git(repo, "remote", "add", "local-origin", str(remote))
    sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
    return repo, remote, sha


def _approved_for(repo, sha, origin="https://github.com/kyamada1928/return-deadline-theater"):
    return {
        "repository": "kyamada1928/return-deadline-theater",
        "local_path": str(repo),
        "origin": origin,
        "bootstrap_commit": sha,
    }


def _plan_for(approved):
    plan = _load_plan()
    plan["target"] = dict(approved)
    return plan


def _import_repair():
    from scripts.fleet_ready_repair import RepairBlocked, run_fleet_ready_repair, validate_repair_plan

    return RepairBlocked, run_fleet_ready_repair, validate_repair_plan


def test_prepared_plan_matches_current_trusted_bootstrap_contract():
    RepairBlocked, _run, validate_repair_plan = _import_repair()
    plan = _load_plan()

    validate_repair_plan(plan)

    assert plan["plan_id"] == "M7-3C-RETURN-DEADLINE-THEATER-FLEET-READY-REPAIR"
    assert plan["status"] == "PREPARED_NOT_EXECUTED"
    assert plan["target"]["repository"] == "kyamada1928/return-deadline-theater"
    assert plan["target"]["local_path"] == "/Users/example/workplaces/return-deadline-theater"
    assert plan["target"]["origin"] == "https://github.com/kyamada1928/return-deadline-theater"
    assert plan["target"]["bootstrap_commit"] == "f8d8438ccd85725287a872d26b9f8fdd7236c2d4"
    assert {item["path"] for item in plan["intended_changes"]} == {
        "AGENTS.md",
        ".agent-kit.yml",
        "verify.sh",
        "refs/remotes/origin/HEAD",
    }
    historical = json.loads((ROOT / "docs" / "m7-3a3-return-deadline-theater-bootstrap-trial.json").read_text(encoding="utf-8"))
    committed = json.loads(
        subprocess.check_output(
            ["git", "show", "HEAD:docs/m7-3a3-return-deadline-theater-bootstrap-trial.json"],
            cwd=ROOT,
            text=True,
        )
    )
    assert historical == committed
    evidence = json.loads((ROOT / "docs" / "m7-3d-return-deadline-theater-fleet-ready-repair-operator.json").read_text(encoding="utf-8"))
    assert evidence["status"] == "OPERATOR_READY_NOT_EXECUTED"
    assert evidence["live_repair_executed"] is False
    assert evidence["consumer_mutation"] == "NONE"
    assert evidence["fleet_live_mutation"] == "NONE"


def test_exact_repository_identity_required(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    plan = _plan_for(_approved_for(repo, sha))
    plan["target"]["repository"] = "kyamada1928/other-product"

    with pytest.raises(RepairBlocked, match="repository identity"):
        run_fleet_ready_repair(plan, approved=_approved_for(repo, sha), execute=True)


def test_wrong_origin_blocks(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path, origin="https://github.com/kyamada1928/other.git")
    approved = _approved_for(repo, sha)
    plan = _plan_for(approved)

    with pytest.raises(RepairBlocked, match="origin"):
        run_fleet_ready_repair(plan, approved=approved, execute=True)


def test_dirty_working_tree_blocks(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    (repo / "README.md").write_text(HISTORICAL_README + "dirty\n", encoding="utf-8")
    approved = _approved_for(repo, sha)
    plan = _plan_for(approved)

    with pytest.raises(RepairBlocked, match="dirty"):
        run_fleet_ready_repair(plan, approved=approved, execute=True)


def test_unexpected_file_drift_blocks(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    (repo / "README.md").write_text(HISTORICAL_README + "unexpected\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "unexpected readme drift")
    approved = _approved_for(repo, sha)
    plan = _plan_for(approved)

    with pytest.raises(RepairBlocked, match="unexpected"):
        run_fleet_ready_repair(plan, approved=approved, execute=True)


def test_bootstrap_ancestry_mismatch_blocks(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    approved = _approved_for(repo, "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    plan = _plan_for(approved)

    with pytest.raises(RepairBlocked, match="ancestry|bootstrap commit"):
        run_fleet_ready_repair(plan, approved=approved, execute=True)


def test_repair_writes_only_approved_trusted_files(tmp_path):
    _blocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, remote, sha = _historical_repo(tmp_path, origin=str(tmp_path / "origin.git"))
    approved = _approved_for(repo, sha, origin=str(remote))
    plan = _plan_for(approved)
    recorded = []

    def git(args, cwd, check=True):
        recorded.append(list(args))
        return _git(cwd, *args, check=check)

    result = run_fleet_ready_repair(plan, approved=approved, execute=True, git=git, push=True)

    assert result["result"] == "REPAIR_BRANCH_PUSHED"
    assert (repo / "AGENTS.md").read_text(encoding="utf-8").strip()
    assert (repo / "AGENTS.md").read_text(encoding="utf-8") == _agents_md_text()
    yml = (repo / ".agent-kit.yml").read_text(encoding="utf-8")
    assert yml == _agent_kit_preview(_agent_kit_config())
    assert "packageManager: none" in yml
    assert "writablePaths:" in yml
    assert "limits:" in yml
    assert "maxRepairAttempts:" in yml
    assert '- "**/*.pem"' in yml
    assert '- "**/*.key"' in yml
    assert "    argv:" in yml
    assert "      - ./verify.sh" in yml
    for line in yml.splitlines():
        assert not YAML_ALIAS_UNQUOTED.search(line), line
    verify = repo / "verify.sh"
    assert verify.is_file()
    assert verify.stat().st_mode & stat.S_IXUSR
    assert verify.read_text(encoding="utf-8") == _verify_sh_text()
    assert (repo / "README.md").read_text(encoding="utf-8") == HISTORICAL_README
    origin_head = _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").stdout.strip()
    assert origin_head == "origin/main"
    assert _git(repo, "rev-parse", "main").stdout.strip() == sha
    assert _git(repo, "branch", "--show-current").stdout.strip() == "chore/fleet-ready-bootstrap-repair"
    changed = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").stdout.split()
    assert set(changed) == {"AGENTS.md", ".agent-kit.yml", "verify.sh"}
    assert not any(args and args[0] in {"reset", "clean", "stash"} for args in recorded)
    assert not any(args[:1] == ["push"] and "main" in args for args in recorded)
    assert not any("--force" in args or "-f" in args for args in recorded)
    assert not any(args[:1] == ["label"] or "labels" in args or "issues" in args for args in recorded)
    joined = " ".join(" ".join(args) for args in recorded)
    assert "agent:ready" not in joined
    assert "fleet-registry" not in joined
    assert "gh " not in joined


def test_execute_false_does_not_mutate(tmp_path):
    _blocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    approved = _approved_for(repo, sha)
    plan = _plan_for(approved)

    result = run_fleet_ready_repair(plan, approved=approved, execute=False)

    assert result["result"] == "DRY_RUN_PREFLIGHT_PASSED"
    assert not (repo / "AGENTS.md").exists()
    assert not (repo / "verify.sh").exists()
    assert (repo / ".agent-kit.yml").read_text(encoding="utf-8") == HISTORICAL_AGENT_KIT
    assert _git(repo, "branch", "--show-current").stdout.strip() == "main"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == sha


def test_repair_does_not_call_github_or_fleet_mutation(tmp_path):
    _blocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, remote, sha = _historical_repo(tmp_path, origin=str(tmp_path / "origin.git"))
    approved = _approved_for(repo, sha, origin=str(remote))
    plan = _plan_for(approved)

    def forbidden_gh(*_args, **_kwargs):
        raise AssertionError("GitHub mutation is forbidden")

    result = run_fleet_ready_repair(
        plan,
        approved=approved,
        execute=True,
        push=False,
        gh=forbidden_gh,
        mutate_fleet_registry=forbidden_gh,
        create_issue=forbidden_gh,
        create_label=forbidden_gh,
    )

    assert result["labels_mutated"] is False
    assert result["issues_created"] is False
    assert result["fleet_registry_mutated"] is False
    assert result["agent_ready_added"] is False
    assert result["main_updated"] is False


def test_operator_cli_is_explicit_and_does_not_auto_run(tmp_path, monkeypatch):
    from scripts.run_fleet_ready_repair import main

    calls = []

    monkeypatch.setattr(
        "scripts.run_fleet_ready_repair.run_fleet_ready_repair",
        lambda plan, **kwargs: calls.append((plan["plan_id"], kwargs.get("execute"), kwargs.get("push")))
        or {"result": "DRY"},
    )
    code = main([str(PLAN_PATH)])
    assert code == 0
    assert calls == [("M7-3C-RETURN-DEADLINE-THEATER-FLEET-READY-REPAIR", True, True)]


def test_wrong_local_path_blocks(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    wrong = tmp_path / "other-product"
    wrong.mkdir()
    approved = _approved_for(wrong, sha)
    plan = _plan_for(approved)

    with pytest.raises(RepairBlocked, match="local path"):
        run_fleet_ready_repair(plan, approved=approved, execute=True)


def test_wrong_branch_blocks(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    _git(repo, "checkout", "-b", "not-main")
    approved = _approved_for(repo, sha)
    plan = _plan_for(approved)

    with pytest.raises(RepairBlocked, match="branch"):
        run_fleet_ready_repair(plan, approved=approved, execute=True)


def test_repair_plan_mismatch_blocks(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    approved = _approved_for(repo, sha)
    plan = _plan_for(approved)
    plan["intended_changes"] = [
        {"action": "rewrite", "path": "README.md", "source": "product_text"},
    ]

    with pytest.raises(RepairBlocked, match="trusted bootstrap contract"):
        run_fleet_ready_repair(plan, approved=approved, execute=True)


def test_product_text_cannot_override_trusted_files(tmp_path):
    _blocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, remote, sha = _historical_repo(tmp_path, origin=str(tmp_path / "origin.git"))
    approved = _approved_for(repo, sha, origin=str(remote))
    plan = _plan_for(approved)
    plan["product_agents_md"] = "# Product override\n"
    plan["product_verify_sh"] = "#!/bin/sh\necho hijacked\n"
    plan["agent_kit_override"] = "schemaVersion: 99\n"

    result = run_fleet_ready_repair(plan, approved=approved, execute=True, push=False)

    assert result["result"] == "REPAIR_COMMITTED"
    assert (repo / "AGENTS.md").read_text(encoding="utf-8") == _agents_md_text()
    assert (repo / ".agent-kit.yml").read_text(encoding="utf-8") == _agent_kit_preview(_agent_kit_config())
    assert (repo / "verify.sh").read_text(encoding="utf-8") == _verify_sh_text()


def test_existing_repair_branch_is_not_overwritten(tmp_path):
    RepairBlocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, remote, sha = _historical_repo(tmp_path, origin=str(tmp_path / "origin.git"))
    _git(repo, "branch", "chore/fleet-ready-bootstrap-repair")
    approved = _approved_for(repo, sha, origin=str(remote))
    plan = _plan_for(approved)

    with pytest.raises(RepairBlocked, match="already exists"):
        run_fleet_ready_repair(plan, approved=approved, execute=True, push=False)

    assert _git(repo, "branch", "--show-current").stdout.strip() == "main"
    assert not (repo / "AGENTS.md").exists()


def test_dry_run_produces_zero_mutation(tmp_path):
    _blocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, _remote, sha = _historical_repo(tmp_path)
    approved = _approved_for(repo, sha)
    plan = _plan_for(approved)
    recorded = []

    def git(args, cwd, check=True):
        recorded.append(list(args))
        return _git(cwd, *args, check=check)

    result = run_fleet_ready_repair(plan, approved=approved, execute=False, git=git, push=False)

    assert result["result"] == "DRY_RUN_PREFLIGHT_PASSED"
    assert result["planned_mutations"] == [
        {"action": "add", "path": "AGENTS.md"},
        {"action": "replace", "path": ".agent-kit.yml"},
        {"action": "add", "executable": True, "path": "verify.sh"},
        {"action": "canonicalize", "expected": "origin/main", "path": "refs/remotes/origin/HEAD"},
    ]
    assert result["repair_branch"] == "chore/fleet-ready-bootstrap-repair"
    assert not (repo / "AGENTS.md").exists()
    assert not (repo / "verify.sh").exists()
    assert (repo / ".agent-kit.yml").read_text(encoding="utf-8") == HISTORICAL_AGENT_KIT
    assert _git(repo, "branch", "--show-current").stdout.strip() == "main"
    assert not any(args and args[0] in {"switch", "checkout", "commit", "push", "add"} for args in recorded)
    assert not any(args and args[0] in {"reset", "clean", "stash"} for args in recorded)


def test_operator_cli_dry_run_does_not_execute(monkeypatch):
    from scripts.run_fleet_ready_repair import main

    calls = []

    monkeypatch.setattr(
        "scripts.run_fleet_ready_repair.run_fleet_ready_repair",
        lambda plan, **kwargs: calls.append(kwargs) or {
            "result": "DRY_RUN_PREFLIGHT_PASSED",
            "planned_mutations": [],
        },
    )
    code = main([str(PLAN_PATH), "--dry-run"])
    assert code == 0
    assert calls == [{"execute": False, "push": False}]


def test_repair_uses_dedicated_chore_branch(tmp_path):
    _blocked, run_fleet_ready_repair, _validate = _import_repair()
    repo, remote, sha = _historical_repo(tmp_path, origin=str(tmp_path / "origin.git"))
    approved = _approved_for(repo, sha, origin=str(remote))
    plan = _plan_for(approved)

    result = run_fleet_ready_repair(plan, approved=approved, execute=True, push=False)

    assert result["repair_branch"] == "chore/fleet-ready-bootstrap-repair"
    assert _git(repo, "branch", "--show-current").stdout.strip() == "chore/fleet-ready-bootstrap-repair"
    assert _git(repo, "rev-parse", "main").stdout.strip() == sha
