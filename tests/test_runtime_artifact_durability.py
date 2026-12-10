import json
import shutil
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts.completion_feedback_bridge import LineageError, build_decision_context, run_completion_feedback_bridge
from scripts.m8_telegram_live_trial import require_m8_callback_decision_id
from scripts.openclaw_telegram_render import BUTTON_DELIVERY
from scripts.production_v1_issue_ready import _issue_ready_prompt_name, maybe_send_issue_ready_prompt
from scripts.production_v1_runner import load_state, save_state
from scripts.production_v1_supervisor import supervise_once
from scripts.runtime_state import (
    RuntimeStateError,
    StateMigrationError,
    artifact_ref_for_path,
    load_manifest,
    migrate_legacy_state,
    resolve_artifact_ref,
    run_artifact_refs,
)
from tests.test_completion_feedback_next_slice import (
    GOAL_HANDOFF_REF,
    GOAL_REF,
    PRODUCT,
    REPO,
    S1_HANDOFF_REF,
    _goal_run,
    _identity,
    _observation,
    _resolve,
    layout,  # noqa: F401  (pytest fixture)
)


RECEIPT = "completion-feedback-IDEA-TEST-001-issue-7.json"
TRACKED = (GOAL_REF, GOAL_HANDOFF_REF, S1_HANDOFF_REF)
CARD_ACTIVE_AT = datetime(2026, 10, 2, 15, 0, tzinfo=timezone.utc)


def _prepared_completion_run(root, state, monkeypatch):
    _goal_run(root, state)
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: _observation())
    prepared = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=False, send_telegram=False)
    assert prepared["result"] == "prepared"
    return prepared, Path(prepared["production_v1_run"]["path"])


def _select_and_prepare_artifacts(root, state, run_path):
    run = load_state(run_path)
    decision = {"decision_id": run["pending_decision_context"]["decision_id"], "result": "selected", "source_run": run["run_id"]}
    result = supervise_once(run, {"product_decisions": [decision], "fleet_status": "ACTIVE"}, root=root, state_dir=state)
    save_state(result["run"], run_path)
    return result["run"]


def _fresh_root(tmp_path, root):
    fresh = tmp_path / "fresh-checkout"
    for ref in TRACKED:
        (fresh / ref).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / ref, fresh / ref)
    for name in ("m9-normalized-outcomes.json", "m9-portfolio-knowledge.json"):
        shutil.copy2(root / "docs" / name, fresh / "docs" / name)
    return fresh


def _complete_s2(run_path, *, issue=9, pr=10):
    run = load_state(run_path)
    run["state"] = "COMPLETE"
    run["external_identities"] = {"repository": REPO, "github_issue_number": issue, "pull_request_number": pr}
    save_state(run, run_path)
    return run


def test_receipt_is_written_atomically_into_the_state_root_not_docs(layout, monkeypatch):
    root, docs, state = layout
    prepared, run_path = _prepared_completion_run(root, state, monkeypatch)

    receipt_path = state / RECEIPT
    assert prepared["receipt_path"] == f"state:{RECEIPT}"
    assert not (docs / RECEIPT).exists()
    assert stat.S_IMODE(receipt_path.stat().st_mode) == 0o600
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["artifact_type"] == "completion_feedback_receipt"
    assert receipt["decision_id"] == "DEC-CFB-IDEA-TEST-001-7-OPS-V1-S2"
    run = load_state(run_path)
    assert f"state:{RECEIPT}" in run["source_artifact_refs"]
    consumption = json.loads((state / "completion-feedback-consumptions.json").read_text(encoding="utf-8"))
    assert {item["feedback_artifact"] for item in consumption["consumptions"]} == {f"state:{RECEIPT}"}


def test_s2_artifacts_live_in_the_state_root_under_canonical_identity(layout, monkeypatch):
    root, docs, state = layout
    _prepared, run_path = _prepared_completion_run(root, state, monkeypatch)

    run = _select_and_prepare_artifacts(root, state, run_path)

    assert run["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert run["artifact_refs"] == run_artifact_refs(run)
    assert run["artifact_refs"]["common_handoff"] == f"state:run-artifacts/{PRODUCT}/cfb-{PRODUCT}-i7/common-handoff.json"
    directory = state / "run-artifacts" / PRODUCT / f"cfb-{PRODUCT}-i7"
    assert sorted(path.name for path in directory.iterdir()) == ["common-handoff.json", "issue-draft.json", "issue-preview.md"]
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / "common-handoff.json").stat().st_mode) == 0o600
    assert not list(docs.glob("production-v1-run-i7-*"))


def test_s2_completion_leads_to_s3_from_a_fresh_checkout(layout, monkeypatch, tmp_path):
    root, _docs, state = layout
    _prepared, run_path = _prepared_completion_run(root, state, monkeypatch)
    run = _select_and_prepare_artifacts(root, state, run_path)
    handoff = json.loads(resolve_artifact_ref(run["artifact_refs"]["common_handoff"], root=root, state_dir=state).read_text(encoding="utf-8"))
    _complete_s2(run_path)
    fresh = _fresh_root(tmp_path, root)

    resolved = _resolve(fresh, state, issue=9, completed=handoff["acceptance_criteria"], work_item=run["work_item_id"])

    assert resolved["handoff_scope"] == "product_goal_slice"
    assert resolved["proposal"]["completed_slice"]["slice_id"] == "OPS-V1-S2"
    assert resolved["proposal"]["slice"]["slice_id"] == "OPS-V1-S3"
    identity = dict(_identity(issue=9, pr=10, work_item=run["work_item_id"]))
    context = build_decision_context(identity=identity, handoff=resolved["handoff"], proposal=resolved["proposal"], source_run="cfb-IDEA-TEST-001-i9")
    assert require_m8_callback_decision_id(context["decision_id"]) == "DEC-CFB-IDEA-TEST-001-9-OPS-V1-S3"


LEGACY_I7 = {
    "common_handoff": "docs/production-v1-run-i7-common-handoff.json",
    "issue_draft": "docs/production-v1-run-i7-issue-draft.json",
    "issue_preview": "docs/production-v1-run-i7-issue-preview.md",
}


def _with_legacy_docs_artifacts(root, state, run):
    for name, ref in LEGACY_I7.items():
        shutil.copy2(resolve_artifact_ref(run["artifact_refs"][name], root=root, state_dir=state), root / ref)
    shutil.rmtree(state / "run-artifacts")
    run["source_artifact_refs"] = [ref for ref in run["source_artifact_refs"] if ref not in run["artifact_refs"].values()] + list(LEGACY_I7.values())
    run["artifact_refs"] = dict(LEGACY_I7)
    return run


def test_inflight_run_with_legacy_docs_artifacts_relocates_without_touching_its_gate(layout, monkeypatch):
    root, docs, state = layout
    _prepared, run_path = _prepared_completion_run(root, state, monkeypatch)
    run = _with_legacy_docs_artifacts(root, state, _select_and_prepare_artifacts(root, state, run_path))
    legacy = LEGACY_I7
    run["issue_ready_gate"] = {
        "telegram_send_state": "sent",
        "button_delivery": BUTTON_DELIVERY,
        "telegram": {"provider": "discord", "messageId": "1555", "expiresAt": "2026-10-03T14:16:00Z", "fingerprint": "sha256:abc"},
    }
    gate_before = json.loads(json.dumps(run["issue_ready_gate"]))

    relocated = supervise_once(run, {"fleet_status": "ACTIVE"}, root=root, state_dir=state)["run"]

    assert relocated["state"] == "WAITING_AGENT_READY_CONFIRMATION"
    assert relocated["human_decisions"] == run["human_decisions"]
    assert relocated["artifact_refs"] == run_artifact_refs(relocated)
    assert not set(legacy.values()) & set(relocated["source_artifact_refs"])
    assert relocated["issue_ready_gate"]["telegram"] == gate_before["telegram"]
    sent = []
    again = maybe_send_issue_ready_prompt(relocated, root=root, state_dir=state, sender=sent.append, authority={"ok": True, "authority_transport": "discord"}, now=CARD_ACTIVE_AT)
    assert again["send_status"] == "already_sent"
    assert sent == []
    for ref in relocated["artifact_refs"].values():
        assert resolve_artifact_ref(ref, root=root, state_dir=state).exists()


def test_running_slice_with_docs_artifacts_continues_to_s3_from_a_fresh_checkout_after_migration(layout, monkeypatch, tmp_path):
    root, docs, state = layout
    _prepared, run_path = _prepared_completion_run(root, state, monkeypatch)
    run = _with_legacy_docs_artifacts(root, state, _select_and_prepare_artifacts(root, state, run_path))
    run["state"] = "IMPLEMENTATION_RUNNING"
    run["external_identities"] = {"repository": REPO, "github_issue_number": 9}
    save_state(run, run_path)
    handoff = json.loads((root / LEGACY_I7["common_handoff"]).read_text(encoding="utf-8"))
    _complete_s2(run_path)
    with pytest.raises(LineageError):
        _resolve(_fresh_root(tmp_path / "before", root), state, issue=9, completed=handoff["acceptance_criteria"], work_item=run["work_item_id"])

    migrate_legacy_state(docs, state, now="2026-10-02T15:00:00Z")
    fresh = _fresh_root(tmp_path / "after", root)
    resolved = _resolve(fresh, state, issue=9, completed=handoff["acceptance_criteria"], work_item=run["work_item_id"])

    assert resolved["proposal"]["completed_slice"]["slice_id"] == "OPS-V1-S2"
    assert resolved["proposal"]["slice"]["slice_id"] == "OPS-V1-S3"


def test_docs_artifacts_of_active_runs_migrate_once_and_win_over_docs(layout):
    root, docs, state = layout
    for ref in LEGACY_I7.values():
        (root / ref).write_text(f"{{\"ref\": \"{ref}\"}}\n" if ref.endswith(".json") else "# preview\n", encoding="utf-8")
    (docs / "production-v1-run-003-common-handoff.json").write_text("{\"historical\": true}\n", encoding="utf-8")
    active = {"run_id": "cfb-P-i7", "state": "IMPLEMENTATION_RUNNING", "artifact_refs": dict(LEGACY_I7), "source_artifact_refs": list(LEGACY_I7.values())}
    historical = {"run_id": "production-v1-003", "state": "COMPLETE", "artifact_refs": {"common_handoff": "docs/production-v1-run-003-common-handoff.json"}}
    (state / "production-v1-run-i7-state.json").write_text(json.dumps(active), encoding="utf-8")
    (state / "production-v1-run-003-state.json").write_text(json.dumps(historical), encoding="utf-8")

    report = migrate_legacy_state(docs, state, now="2026-10-02T15:00:00Z")

    copied = sorted(item["name"] for item in report["files"] if item["outcome"] == "copy")
    assert copied == sorted(f"legacy-docs/{Path(ref).name}" for ref in LEGACY_I7.values())
    assert stat.S_IMODE((state / "legacy-docs").stat().st_mode) == 0o700
    migrated = state / "legacy-docs" / "production-v1-run-i7-common-handoff.json"
    assert stat.S_IMODE(migrated.stat().st_mode) == 0o600
    assert load_manifest(state)["entries"]["legacy-docs/production-v1-run-i7-common-handoff.json"]["source_sha256"]
    assert resolve_artifact_ref(LEGACY_I7["common_handoff"], root=root, state_dir=state) == migrated
    historical_ref = "docs/production-v1-run-003-common-handoff.json"
    assert resolve_artifact_ref(historical_ref, root=root, state_dir=state) == root / historical_ref
    (root / LEGACY_I7["common_handoff"]).write_text("{\"stale\": true}\n", encoding="utf-8")
    assert migrate_legacy_state(docs, state)["result"] == "up-to-date"
    assert json.loads(migrated.read_text(encoding="utf-8")) == {"ref": LEGACY_I7["common_handoff"]}
    for ref in LEGACY_I7.values():
        (root / ref).unlink()
    assert resolve_artifact_ref(LEGACY_I7["common_handoff"], root=root, state_dir=state) == migrated


def test_conflicting_migrated_docs_artifact_fails_closed(layout):
    root, docs, state = layout
    (root / LEGACY_I7["common_handoff"]).write_text("{\"a\": 1}\n", encoding="utf-8")
    active = {"run_id": "cfb-P-i7", "state": "WAITING_FINAL_MERGE", "artifact_refs": {"common_handoff": LEGACY_I7["common_handoff"]}}
    (state / "production-v1-run-i7-state.json").write_text(json.dumps(active), encoding="utf-8")
    (state / "legacy-docs").mkdir()
    (state / "legacy-docs" / "production-v1-run-i7-common-handoff.json").write_text("{\"a\": 2}\n", encoding="utf-8")

    with pytest.raises(StateMigrationError, match="conflict"):
        migrate_legacy_state(docs, state)
    assert json.loads((state / "legacy-docs" / "production-v1-run-i7-common-handoff.json").read_text(encoding="utf-8")) == {"a": 2}


def _legacy_receipt(docs, decision_id="DEC-CFB-IDEA-TEST-001-7-OPS-V1-S2"):
    receipt = {
        "schema_version": 1,
        "artifact_type": "completion_feedback_receipt",
        "identity": {"product_id": PRODUCT, "repository": REPO, "issue_number": 7},
        "decision_id": decision_id,
    }
    (docs / RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def test_legacy_docs_receipt_migrates_once_with_audit_and_is_never_read_again(layout):
    _root, docs, state = layout
    receipt = _legacy_receipt(docs)

    report = migrate_legacy_state(docs, state, now="2026-10-02T15:00:00Z")

    assert [item["name"] for item in report["files"] if item["outcome"] == "copy"] == [RECEIPT]
    assert json.loads((state / RECEIPT).read_text(encoding="utf-8")) == receipt
    entry = load_manifest(state)["entries"][RECEIPT]
    assert entry["source_sha256"] == entry["destination_sha256"]
    (docs / RECEIPT).write_text(json.dumps({**receipt, "decision_id": "DEC-STALE"}) + "\n", encoding="utf-8")
    assert resolve_artifact_ref(f"docs/{RECEIPT}", root=docs.parent, state_dir=state) == state / RECEIPT
    assert migrate_legacy_state(docs, state)["result"] == "up-to-date"
    assert json.loads((state / RECEIPT).read_text(encoding="utf-8"))["decision_id"] == receipt["decision_id"]


def test_receipt_conflict_fails_closed_and_copies_nothing(layout):
    _root, docs, state = layout
    _legacy_receipt(docs)
    (state / RECEIPT).write_text(json.dumps({"artifact_type": "completion_feedback_receipt", "decision_id": "DEC-OTHER"}) + "\n", encoding="utf-8")
    (docs / "production-v1-run-x-state.json").write_text(json.dumps({"run_id": "x", "state": "COMPLETE"}) + "\n", encoding="utf-8")

    with pytest.raises(StateMigrationError, match="conflict"):
        migrate_legacy_state(docs, state)

    assert not (state / "production-v1-run-x-state.json").exists()
    assert json.loads((state / RECEIPT).read_text(encoding="utf-8"))["decision_id"] == "DEC-OTHER"


def test_receipt_without_identity_fails_schema_validation(layout):
    _root, docs, state = layout
    (docs / RECEIPT).write_text(json.dumps({"artifact_type": "completion_feedback_receipt", "decision_id": "D"}) + "\n", encoding="utf-8")

    with pytest.raises(StateMigrationError, match="invalid"):
        migrate_legacy_state(docs, state)
    assert not (state / RECEIPT).exists()


def test_artifact_refs_are_collision_free_and_traversal_safe(tmp_path):
    first = run_artifact_refs({"product_id": "P1", "run_id": "cfb-P1-i7"})
    second = run_artifact_refs({"product_id": "P2", "run_id": "cfb-P2-i7"})
    same_suffix = run_artifact_refs({"product_id": "bookshelf", "run_id": "production-v1-20260901-003"})
    old_suffix = run_artifact_refs({"product_id": "bookshelf", "run_id": "production-v1-20260824-003"})
    assert len({first["common_handoff"], second["common_handoff"], same_suffix["common_handoff"], old_suffix["common_handoff"]}) == 4
    unsafe = run_artifact_refs({"product_id": "製品/../x", "run_id": "run id"})["common_handoff"]
    assert ".." not in unsafe.split("/") and " " not in unsafe
    for ref in ("state:../escape.json", "state:/abs.json", "state:"):
        with pytest.raises(RuntimeStateError):
            resolve_artifact_ref(ref, root=tmp_path, state_dir=tmp_path / "state")
    path = resolve_artifact_ref(first["issue_draft"], root=tmp_path, state_dir=tmp_path / "state")
    assert artifact_ref_for_path(path, root=tmp_path, state_dir=tmp_path / "state") == first["issue_draft"]
    assert _issue_ready_prompt_name({"run_id": "cfb-P1-i7"}) != _issue_ready_prompt_name({"run_id": "cfb-P2-i7"})


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.mark.parametrize("move", ["branch-switch", "detached-head"])
def test_runtime_artifacts_survive_branch_switch_and_detached_head(layout, monkeypatch, tmp_path, move):
    root, _docs, state = layout
    _goal_run(root, state)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "-c", "user.email=t@example.com", "-c", "user.name=t", "add", ".")
    _git(root, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "tracked artifacts")
    monkeypatch.setattr("scripts.completion_feedback_bridge.observe_completion", lambda **_k: _observation())
    prepared = run_completion_feedback_bridge(repository=REPO, issue_number=7, root=root, state_dir=state, dry_run=False, send_telegram=False)
    run_path = Path(prepared["production_v1_run"]["path"])
    run = _select_and_prepare_artifacts(root, state, run_path)
    porcelain = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root, capture_output=True, text=True).stdout
    assert not [line for line in porcelain.splitlines() if not line[3:].startswith("docs/m9-")]

    _git(root, "stash", "-q", "--include-untracked")
    if move == "branch-switch":
        _git(root, "checkout", "-q", "-b", "other")
    else:
        _git(root, "checkout", "-q", "--detach")

    assert (state / RECEIPT).exists()
    for ref in run["artifact_refs"].values():
        assert resolve_artifact_ref(ref, root=root, state_dir=state).exists()
    handoff = json.loads(resolve_artifact_ref(run["artifact_refs"]["common_handoff"], root=root, state_dir=state).read_text(encoding="utf-8"))
    _complete_s2(run_path)
    resolved = _resolve(root, state, issue=9, completed=handoff["acceptance_criteria"], work_item=run["work_item_id"])
    assert resolved["proposal"]["slice"]["slice_id"] == "OPS-V1-S3"
