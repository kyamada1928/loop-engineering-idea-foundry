import json
import stat
import subprocess
from pathlib import Path

import pytest

from scripts import runtime_state
from scripts.production_v1_runner import advance_run, create_run, load_state, save_state
from scripts.runtime_state import (
    LegacyStateWriteError,
    RuntimeStateError,
    StateMigrationError,
    atomic_write_json,
    load_manifest,
    migrate_legacy_state,
    prepare_runtime_state,
    production_v1_state_dir,
    resolve_state_dir,
    resolve_state_file,
    semantic_snapshot,
    state_root,
)


def _run(run_id="production-v1-run-durability-001"):
    return advance_run(
        create_run(
            run_id=run_id,
            run_type="existing-project",
            work_item_id="PV1-DURABILITY-001",
            repository="owner/product",
            product_id="product",
            proposal_id="PV1-DURABILITY",
        )
    )


def _write_raw(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def legacy_docs(tmp_path, monkeypatch):
    """A stand-in for the repository docs/ directory that holds legacy runtime state."""
    legacy = tmp_path / "repo" / "docs"
    legacy.mkdir(parents=True)
    monkeypatch.setattr(runtime_state, "LEGACY_STATE_DIR", legacy)
    return legacy


def _seed_legacy(legacy, run=None):
    run = run or _run()
    _write_raw(legacy / f"production-v1-run-{run['run_id']}-state.json", run)
    _write_raw(legacy / "m8-telegram-product-decisions-log.json", [])
    _write_raw(legacy / "production-v1-telegram-notification-ledger.json", {"schema_version": 1, "notifications": []})
    _write_raw(legacy / "production-v1-run-003-common-handoff.json", {"artifact": "design"})
    return run


def test_state_root_prefers_explicit_env_then_xdg_then_home(tmp_path):
    assert state_root({"IDEA_FOUNDRY_STATE_ROOT": str(tmp_path / "explicit"), "XDG_STATE_HOME": "/x", "HOME": "/h"}) == tmp_path / "explicit"
    assert state_root({"XDG_STATE_HOME": str(tmp_path / "xdg"), "HOME": "/h"}) == tmp_path / "xdg" / "idea-foundry"
    assert state_root({"HOME": str(tmp_path)}) == tmp_path / ".local" / "state" / "idea-foundry"
    assert production_v1_state_dir({"HOME": str(tmp_path)}).name == "production-v1"


def test_runtime_state_uses_product_loop_legacy_state_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("IDEA_FOUNDRY_STATE_ROOT", raising=False)
    assert runtime_state.production_v1_state_dir() == tmp_path / ".local" / "state" / "idea-foundry" / "production-v1"


def test_runtime_state_accepts_the_canonical_compatibility_state_root_env(monkeypatch, tmp_path):
    explicit = tmp_path / "state-root"
    monkeypatch.setenv("LOOP_ENGINEERING_PRODUCT_STATE_ROOT", str(explicit))
    monkeypatch.delenv("IDEA_FOUNDRY_STATE_ROOT", raising=False)

    assert runtime_state.production_v1_state_dir() == explicit / "production-v1"


def test_canonical_compatibility_state_root_env_prevents_xdg_split_brain_guard(monkeypatch, tmp_path):
    explicit = tmp_path / "selected-state"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("LOOP_ENGINEERING_PRODUCT_STATE_ROOT", str(explicit))

    runtime_state._reject_divergent_default_root()


def test_legacy_docs_dir_is_a_deprecated_alias_for_the_canonical_root(legacy_docs, tmp_path):
    canonical = production_v1_state_dir()
    assert resolve_state_dir(None) == canonical
    assert resolve_state_dir(legacy_docs) == canonical
    assert resolve_state_dir("docs") == canonical
    assert resolve_state_dir(tmp_path / "isolated") == tmp_path / "isolated"


def test_legacy_runtime_file_references_resolve_to_the_canonical_root(legacy_docs):
    canonical = production_v1_state_dir()
    embedded = legacy_docs / "production-v1-current-pending-decision-context.json"
    assert resolve_state_file(str(embedded)) == canonical / embedded.name
    assert resolve_state_file("production-v1-run-005-state.json") == canonical / "production-v1-run-005-state.json"
    artifact = legacy_docs / "production-v1-run-005-common-handoff.json"
    assert resolve_state_file(str(artifact)) == artifact


def test_runtime_state_root_lives_outside_git_and_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEA_FOUNDRY_STATE_ROOT", str(tmp_path / "home" / ".local" / "state" / "idea-foundry"))
    state_dir = runtime_state.ensure_state_dir()
    assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(state_dir.parent.stat().st_mode) == 0o700
    assert json.loads((state_dir / "state-layout.json").read_text())["schema_version"] == 1

    repo = tmp_path / "checkout"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("IDEA_FOUNDRY_STATE_ROOT", str(repo / "state"))
    with pytest.raises(RuntimeStateError, match="outside git"):
        runtime_state.ensure_state_dir()


def test_atomic_write_is_private_and_leaves_no_temp_file(tmp_path):
    path = atomic_write_json(tmp_path / "state" / "production-v1-run-x-state.json", {"run_id": "x"})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == {"run_id": "x"}
    assert [item.name for item in path.parent.iterdir()] == [path.name]


def test_interrupted_write_keeps_previous_state_intact(tmp_path, monkeypatch):
    path = tmp_path / "production-v1-run-x-state.json"
    atomic_write_json(path, {"run_id": "x", "state": "OLD"})

    def crash(*_args, **_kwargs):
        raise OSError("power loss before rename")

    monkeypatch.setattr(runtime_state.os, "replace", crash)
    with pytest.raises(OSError, match="power loss"):
        atomic_write_json(path, {"run_id": "x", "state": "NEW"})
    assert json.loads(path.read_text()) == {"run_id": "x", "state": "OLD"}
    assert [item.name for item in tmp_path.iterdir()] == [path.name]


def test_partial_legacy_write_is_rejected_by_migration(legacy_docs):
    (legacy_docs / "production-v1-run-broken-state.json").write_text('{"run_id": "broken", "sta', encoding="utf-8")
    with pytest.raises(StateMigrationError, match="invalid JSON"):
        migrate_legacy_state(legacy_docs, production_v1_state_dir())
    assert not (production_v1_state_dir() / "production-v1-run-broken-state.json").exists()


def test_runtime_state_is_never_written_to_the_legacy_docs_dir(legacy_docs):
    run = _run()
    with pytest.raises(LegacyStateWriteError):
        save_state(run, legacy_docs / "production-v1-run-durability-001-state.json")
    with pytest.raises(LegacyStateWriteError):
        atomic_write_json(legacy_docs / "production-v1-telegram-notification-ledger.json", {"notifications": []})
    assert list(legacy_docs.iterdir()) == []
    atomic_write_json(legacy_docs / "production-v1-run-001-common-handoff.json", {"artifact": True})


def test_migration_legacy_only_copies_byte_identical_and_records_manifest(legacy_docs):
    run = _seed_legacy(legacy_docs)
    before = semantic_snapshot(legacy_docs)

    report = migrate_legacy_state(legacy_docs, production_v1_state_dir())

    assert report["result"] == "migrated"
    assert report["counts"] == {"copy": 3}
    after = semantic_snapshot(production_v1_state_dir())
    assert after["files"] == before["files"]
    assert after["runs"] == before["runs"]
    assert load_state(production_v1_state_dir() / f"production-v1-run-{run['run_id']}-state.json") == load_state(
        legacy_docs / f"production-v1-run-{run['run_id']}-state.json"
    )
    assert not (production_v1_state_dir() / "production-v1-run-003-common-handoff.json").exists()
    manifest = load_manifest(production_v1_state_dir())
    assert set(manifest["entries"]) == set(before["files"])
    assert all(entry["source_sha256"] == entry["destination_sha256"] for entry in manifest["entries"].values())
    assert sorted(path.name for path in legacy_docs.iterdir()) == sorted([*before["files"], "production-v1-run-003-common-handoff.json"])


def test_migration_new_only_is_up_to_date(legacy_docs):
    state_dir = runtime_state.ensure_state_dir()
    save_state(_run(), state_dir / "production-v1-run-durability-001-state.json")
    before = semantic_snapshot(state_dir)

    report = migrate_legacy_state(legacy_docs, state_dir)

    assert report["result"] == "up-to-date"
    assert semantic_snapshot(state_dir) == before


def test_migration_both_identical_and_both_equivalent_are_accepted(legacy_docs):
    run = _seed_legacy(legacy_docs)
    state_dir = runtime_state.ensure_state_dir()
    name = f"production-v1-run-{run['run_id']}-state.json"
    (state_dir / name).write_bytes((legacy_docs / name).read_bytes())
    (state_dir / "m8-telegram-product-decisions-log.json").write_text("[ ]\n", encoding="utf-8")

    report = migrate_legacy_state(legacy_docs, state_dir)

    outcomes = {item["name"]: item["outcome"] for item in report["files"]}
    assert outcomes[name] == "identical"
    assert outcomes["m8-telegram-product-decisions-log.json"] == "equivalent"
    assert (state_dir / "m8-telegram-product-decisions-log.json").read_text() == "[ ]\n"


def test_migration_conflict_fails_closed_without_copying_anything(legacy_docs):
    run = _seed_legacy(legacy_docs)
    state_dir = runtime_state.ensure_state_dir()
    name = f"production-v1-run-{run['run_id']}-state.json"
    diverged = dict(run, state="BLOCKED", block_reason="diverged")
    _write_raw(state_dir / name, diverged)

    with pytest.raises(StateMigrationError, match="destination exists with different content") as excinfo:
        migrate_legacy_state(legacy_docs, state_dir)

    assert excinfo.value.report["result"] == "blocked"
    assert json.loads((state_dir / name).read_text())["state"] == "BLOCKED"
    assert not (state_dir / "m8-telegram-product-decisions-log.json").exists()
    assert not (state_dir / "migrations" / "legacy-docs-manifest.json").exists()


def test_stale_legacy_copy_never_overrides_newer_canonical_state(legacy_docs):
    run = _seed_legacy(legacy_docs)
    name = f"production-v1-run-{run['run_id']}-state.json"
    migrate_legacy_state(legacy_docs, production_v1_state_dir())
    advanced = dict(load_state(production_v1_state_dir() / name), state="PRODUCT_SELECTED")
    save_state(advanced, production_v1_state_dir() / name)

    report = migrate_legacy_state(legacy_docs, production_v1_state_dir())

    assert report["result"] == "up-to-date"
    assert load_state(production_v1_state_dir() / name)["state"] == "PRODUCT_SELECTED"


def test_branch_switch_rewriting_a_tracked_legacy_copy_is_ignored(legacy_docs):
    _seed_legacy(legacy_docs)
    migrate_legacy_state(legacy_docs, production_v1_state_dir())
    canonical_log = production_v1_state_dir() / "m8-telegram-product-decisions-log.json"
    atomic_write_json(canonical_log, [{"decision_id": "DEC-NEW"}])
    (legacy_docs / "m8-telegram-product-decisions-log.json").write_text('[{"decision_id": "DEC-OTHER-BRANCH"}]\n', encoding="utf-8")

    first = migrate_legacy_state(legacy_docs, production_v1_state_dir())
    second = migrate_legacy_state(legacy_docs, production_v1_state_dir())

    assert {item["outcome"] for item in first["files"] if item["name"] == canonical_log.name} == {"legacy-diverged"}
    assert {item["outcome"] for item in second["files"] if item["name"] == canonical_log.name} == {"legacy-diverged-known"}
    assert json.loads(canonical_log.read_text()) == [{"decision_id": "DEC-NEW"}]


def test_branch_switch_detached_head_and_fresh_checkout_keep_runtime_state(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    legacy = repo / "docs"
    legacy.mkdir(parents=True)
    git = ["git", "-C", str(repo), "-c", "user.email=t@example.invalid", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    (legacy / "README.md").write_text("design\n", encoding="utf-8")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "docs"], check=True)
    monkeypatch.setattr(runtime_state, "LEGACY_STATE_DIR", legacy)
    run = _seed_legacy(legacy)
    state_dir = prepare_runtime_state(legacy)
    name = f"production-v1-run-{run['run_id']}-state.json"
    save_state(dict(load_state(state_dir / name), state="PRODUCT_SELECTED"), state_dir / name)

    subprocess.run([*git, "checkout", "-q", "-b", "other"], check=True)
    subprocess.run([*git, "checkout", "-q", "--detach", "main"], check=True)
    subprocess.run([*git, "clean", "-qfdx"], check=True)
    assert not (legacy / name).exists()

    assert prepare_runtime_state(legacy) == state_dir
    assert load_state(state_dir / name)["state"] == "PRODUCT_SELECTED"


def test_supervisor_legacy_state_dir_argument_migrates_and_uses_canonical_root(legacy_docs, tmp_path):
    from scripts import production_v1_supervisor

    run = _seed_legacy(legacy_docs)

    class Args:
        state_dir = str(legacy_docs)
        decision_log = str(legacy_docs / "m8-telegram-product-decisions-log.json")

    args = production_v1_supervisor._canonicalize_state_args(Args())

    canonical = production_v1_state_dir()
    assert args.state_dir == canonical
    assert args.decision_log == canonical / "m8-telegram-product-decisions-log.json"
    assert args.issue_ready_log == canonical / "production-v1-issue-ready-decisions-log.json"
    report = production_v1_supervisor.active_run_report(args.state_dir)
    assert report["run"]["run_id"] == run["run_id"]
    assert str(canonical) in report["run"]["path"]


def test_kit_callback_with_legacy_docs_paths_writes_only_canonical_state(tmp_path, monkeypatch, capsys):
    from scripts.m8_callback_ingress import main
    from tests.test_human_decision_transport_neutrality import GUILD, HUMAN, IF_CHANNEL, _product_fixture, _set_authority

    legacy = tmp_path / "repo" / "docs"
    _set_authority("discord")
    _, context, context_path, log_path = _product_fixture(legacy, transport="discord")
    legacy_before = {path.name: path.read_bytes() for path in legacy.iterdir()}
    monkeypatch.setattr(runtime_state, "LEGACY_STATE_DIR", legacy)

    code = main(
        [
            "--callback-data",
            f"m8:v1:reject:{context['decision_id']}",
            "--pending-context",
            str(context_path),
            "--decision-log",
            str(log_path),
            "--output",
            str(legacy / "production-v1-product-decision-callback.json"),
            "--state-dir",
            str(legacy),
            "--transport",
            "discord",
            "--discord-message-id",
            "1560000000000000001",
            "--discord-channel-id",
            IF_CHANNEL,
            "--discord-guild-id",
            GUILD,
            "--discord-user-id",
            HUMAN,
        ]
    )

    output = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0
    assert output["append_status"] == "appended"
    canonical = production_v1_state_dir()
    assert json.loads((canonical / "m8-telegram-product-decisions-log.json").read_text())[0]["result"] == "rejected"
    assert (canonical / "production-v1-product-decision-callback.json").exists()
    assert {path.name: path.read_bytes() for path in legacy.iterdir()} == legacy_before


def test_migration_conflict_stops_the_supervisor_before_any_write(legacy_docs, capsys):
    from scripts import production_v1_supervisor

    run = _seed_legacy(legacy_docs)
    state_dir = runtime_state.ensure_state_dir()
    _write_raw(state_dir / f"production-v1-run-{run['run_id']}-state.json", dict(run, state="BLOCKED"))

    class Args:
        state_dir = str(legacy_docs)
        decision_log = str(legacy_docs / "m8-telegram-product-decisions-log.json")
        pid_file = legacy_docs.parent / "supervisor.pid"

    assert production_v1_supervisor._run_loop(Args()) == 2
    assert "fail closed" in capsys.readouterr().out
    assert not Args.pid_file.exists()


def test_cli_dry_run_reports_without_writing(legacy_docs, capsys):
    _seed_legacy(legacy_docs)
    code = runtime_state.main(["migrate", "--legacy-dir", str(legacy_docs), "--dry-run"])
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["result"] == "planned"
    assert not production_v1_state_dir().exists()


def test_snapshot_exposes_only_run_semantics_and_hashes(legacy_docs):
    run = _seed_legacy(legacy_docs)
    snapshot = semantic_snapshot(legacy_docs)
    semantics = snapshot["runs"][f"production-v1-run-{run['run_id']}-state.json"]
    assert semantics["run_id"] == run["run_id"]
    assert set(semantics) == {
        "run_id",
        "product_id",
        "proposal_id",
        "work_item_id",
        "repository",
        "state",
        "pending_gate",
        "external_identities",
        "human_decisions",
        "product_decision_id",
        "issue_ready_decision_id",
        "issue_ready_approval_decision_id",
        "block_reason",
        "transitions",
        "updated_at",
    }
    assert all(len(digest) == 64 for digest in snapshot["files"].values())
