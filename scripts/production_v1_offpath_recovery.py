"""Generic Production V1.1 off-path recovery watcher.

Integrated into the existing supervisor tick. Detects lifecycle/daemon detours,
classifies AUTO / HUMAN / TERMINAL, performs one idempotent recovery when safe,
and sends at most one Telegram recovery notification when human judgment is required.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.completion_feedback_bridge import (
    CompletionFeedbackError,
    LineageError,
    load_consumption_ledger,
    run_completion_feedback_bridge,
)
from scripts.completion_feedback_hold import completion_feedback_hold
from scripts.decision_identity import canonical_digest, machine_token
from scripts.fleet_registry import DEFAULT_FLEET_REGISTRY_PATH, load_fleet_repositories
from scripts.human_decision_authority import load_authority
from scripts.human_decision_reissue import (
    HumanDecisionReissueError,
    active_notification,
    decision_recorded,
    enforce_single_active_card,
    reissue_notification,
    reissue_reason,
)
from scripts.human_decision_transport import telegram_target_required
from scripts.m8_telegram_live_trial import (
    LiveTrialError,
    m8_callback_value,
    require_m8_callback_decision_id,
    resolve_telegram_target,
    sanitize_m8_decision_id,
    send_prompt_via_openclaw,
)
from scripts.production_v1_continuous_loop import (
    AMBIGUOUS_IDENTITY_REASON,
    BOOKSHELF_REPOSITORY,
    LOOP_BLOCKED,
    LOOP_WAITING_PRODUCT_DECISION,
    NON_BOOKSHELF_LOOP_DEFER_REASON,
    load_loop_state,
    save_loop_state,
)
from scripts.production_v1_runner import TERMINAL_STATES, load_state
from scripts.production_v1_telegram_ledger import find_notifications, record_telegram_notification
from scripts.runtime_state import atomic_write_json, prepare_runtime_state, resolve_state_dir


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE_DIR = ROOT / "docs"
DEFAULT_KIT_STATE_ROOT = Path.home() / ".local/state/koki-agent-kit"
DEFAULT_RECOVERY_LEDGER = "production-v1-offpath-recovery-ledger.json"
FLEET_SCANNER_LABEL = "com.koki.agent-kit.fleet-scanner"
FLEET_SCANNER_PLIST = Path.home() / "Library/LaunchAgents" / f"{FLEET_SCANNER_LABEL}.plist"
FLEET_SCANNER_CONFIG = Path.home() / ".config/koki-agent-kit/fleet-scanner.json"

AUTO_RECOVERABLE = "AUTO_RECOVERABLE"
HUMAN_RECOVERY_REQUIRED = "HUMAN_RECOVERY_REQUIRED"
TERMINAL_OR_COMPLETE = "TERMINAL_OR_COMPLETE"
HEALTHY_NOOP = "HEALTHY_NOOP"

WAITING_HUMAN_PREFIXES = ("WAITING_HUMAN", "WAITING_PRODUCT", "WAITING_WRITE", "WAITING_FINAL_MERGE", "WAITING_AGENT")


class OffpathRecoveryError(ValueError):
    pass


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _atomic_json(path, payload):
    atomic_write_json(path, payload)


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_recovery_ledger(path):
    path = Path(path)
    if not path.exists():
        return {"schema_version": 1, "incidents": [], "actions": []}
    payload = _read_json(path)
    if not isinstance(payload, dict):
        raise OffpathRecoveryError("invalid off-path recovery ledger")
    payload.setdefault("incidents", [])
    payload.setdefault("actions", [])
    return payload


def _record_action(ledger_path, action):
    ledger = load_recovery_ledger(ledger_path)
    key = action.get("action_key")
    if key and any(item.get("action_key") == key for item in ledger["actions"]):
        return {"status": "already-recorded", "action": next(item for item in ledger["actions"] if item["action_key"] == key)}
    record = dict(action)
    record.setdefault("recorded_at", _now_iso())
    ledger["actions"].append(record)
    _atomic_json(ledger_path, ledger)
    return {"status": "recorded", "action": record}


def _incident_notified(ledger, incident_key):
    for item in ledger.get("actions") or []:
        if item.get("incident_key") == incident_key and item.get("kind") == "telegram_recovery":
            return item
    return None


def _action_done(ledger, action_key):
    for item in ledger.get("actions") or []:
        if item.get("action_key") == action_key:
            return item
    return None


def observe_fleet_scanner_health(*, runner=subprocess.run, uid=None):
    """Interval LaunchAgents normally show PID=- between ticks; that is healthy when loaded + last exit 0."""
    uid = uid if uid is not None else os.getuid()
    label = f"gui/{uid}/{FLEET_SCANNER_LABEL}"
    if not FLEET_SCANNER_PLIST.exists():
        return {
            "healthy": False,
            "loaded": False,
            "reason": "fleet-scanner-plist-missing",
            "config_ok": FLEET_SCANNER_CONFIG.exists(),
        }
    if not FLEET_SCANNER_CONFIG.exists():
        return {
            "healthy": False,
            "loaded": False,
            "reason": "fleet-scanner-config-missing",
            "config_ok": False,
        }
    result = runner(["launchctl", "print", label], check=False, capture_output=True, text=True)
    if result.returncode != 0:
        return {
            "healthy": False,
            "loaded": False,
            "reason": "fleet-scanner-not-loaded",
            "config_ok": True,
            "detail": (result.stderr or result.stdout or "").strip()[:300],
        }
    text = result.stdout or ""
    last_exit = None
    match = re.search(r"last exit code\s*=\s*(-?\d+|)", text)
    if match:
        raw = match.group(1)
        last_exit = int(raw) if raw not in {"", None} else None
    if last_exit not in {0, None}:
        return {
            "healthy": False,
            "loaded": True,
            "reason": "fleet-scanner-last-exit-nonzero",
            "last_exit_code": last_exit,
            "config_ok": True,
        }
    return {
        "healthy": True,
        "loaded": True,
        "reason": None,
        "last_exit_code": last_exit if last_exit is not None else 0,
        "config_ok": True,
    }


def restart_fleet_scanner_once(*, runner=subprocess.run, uid=None):
    uid = uid if uid is not None else os.getuid()
    domain = f"gui/{uid}"
    label = f"{domain}/{FLEET_SCANNER_LABEL}"
    # bootout may fail if already unloaded; ignore and bootstrap.
    runner(["launchctl", "bootout", label], check=False, capture_output=True, text=True)
    loaded = runner(
        ["launchctl", "bootstrap", domain, str(FLEET_SCANNER_PLIST)],
        check=False,
        capture_output=True,
        text=True,
    )
    if loaded.returncode != 0:
        # Already loaded after partial bootout failure — try kickstart.
        kicked = runner(["launchctl", "kickstart", "-k", label], check=False, capture_output=True, text=True)
        if kicked.returncode != 0:
            return {
                "ok": False,
                "reason": "fleet-scanner-restart-failed",
                "detail": ((loaded.stderr or loaded.stdout or "") + " | " + (kicked.stderr or kicked.stdout or "")).strip()[:400],
            }
    health = observe_fleet_scanner_health(runner=runner, uid=uid)
    return {"ok": bool(health.get("loaded")), "health": health, "reason": health.get("reason")}


def resolve_repository_identity_candidates(*, root, state_dir, kit_state_root, fleet_registry_path=None):
    """Resolve identity for the deferred non-BookShelf COMPLETE run (if any).

    Does not treat unrelated ACTIVE Fleet repositories as competing identities.
    """
    state_dir = Path(state_dir)
    loop_state = load_loop_state(state_dir)
    reason = loop_state.get("block_reason") or ""

    deferred_runs = []
    for path in sorted(state_dir.glob("production-v1-run-*-state.json")):
        try:
            run = load_state(path)
        except Exception:
            continue
        if run.get("state") != "COMPLETE" or run.get("run_type") != "existing-project":
            continue
        repo = run.get("repository")
        if not isinstance(repo, str) or "/" not in repo:
            continue
        if repo == BOOKSHELF_REPOSITORY:
            continue
        deferred_runs.append((path, run))
    deferred_runs.sort(
        key=lambda item: (item[1].get("updated_at") or item[1].get("created_at") or "", item[1].get("run_id") or "", str(item[0]))
    )

    if not deferred_runs:
        return {"candidates": [], "count": 0, "loop_block_reason": reason or None, "unique": None, "focus": None}

    # Competing identities = distinct non-BookShelf COMPLETE run repositories.
    by_repo = {}
    for path, run in deferred_runs:
        repo = run["repository"]
        entry = by_repo.setdefault(
            repo,
            {"repository": repo, "sources": [], "issues": [], "pull_requests": [], "run_ids": []},
        )
        entry["sources"].append(f"run:{run.get('run_id')}:COMPLETE")
        entry["run_ids"].append(run.get("run_id"))
        identities = run.get("external_identities") if isinstance(run.get("external_identities"), dict) else {}
        if identities.get("github_issue_number"):
            entry["issues"].append(identities["github_issue_number"])
        if identities.get("pull_request_number"):
            entry["pull_requests"].append(identities["pull_request_number"])

    focus_repo = deferred_runs[-1][1]["repository"]
    # Corroborate focus repo against Fleet / claims / CFB without widening candidate set.
    focus = by_repo[focus_repo]
    try:
        for item in load_fleet_repositories(fleet_registry_path or DEFAULT_FLEET_REGISTRY_PATH):
            if item.get("identity") == focus_repo and item.get("state") == "ACTIVE":
                focus["sources"].append("fleet:ACTIVE")
    except Exception:
        pass
    claims_root = Path(kit_state_root) / "write-claims" / focus_repo.replace("/", "--", 1)
    if claims_root.exists():
        for claim_path in claims_root.glob("issue-*/claim.json"):
            try:
                claim = _read_json(claim_path)
            except Exception:
                continue
            focus["sources"].append(f"write-claim:{claim.get('state')}")
            try:
                focus["issues"].append(int(claim_path.parent.name.split("-", 1)[1]))
            except ValueError:
                pass
            if claim.get("pullRequestNumber"):
                focus["pull_requests"].append(claim["pullRequestNumber"])
    for path in sorted(state_dir.glob("completion-feedback-*-issue-*.json")):
        try:
            receipt = _read_json(path)
        except Exception:
            continue
        identity = receipt.get("identity") if isinstance(receipt.get("identity"), dict) else {}
        if identity.get("repository") == focus_repo:
            focus["sources"].append("completion-feedback")
            if identity.get("issue_number"):
                focus["issues"].append(identity["issue_number"])
            if identity.get("pull_request_number"):
                focus["pull_requests"].append(identity["pull_request_number"])

    candidates = sorted(by_repo.values(), key=lambda item: item["repository"])
    for item in candidates:
        item["sources"] = sorted(set(item["sources"]))
        item["issues"] = sorted(set(item["issues"]))
        item["pull_requests"] = sorted(set(item["pull_requests"]))
        item["run_ids"] = sorted({rid for rid in item.get("run_ids") or [] if rid})

    return {
        "candidates": candidates,
        "count": len(candidates),
        "loop_block_reason": reason or None,
        "unique": candidates[0] if len(candidates) == 1 else None,
        "focus": focus_repo,
    }


def discover_unconsumed_completions(*, kit_state_root, state_dir, repository=None):
    """Find merged write-claims that look like agent:done completions not yet CFB-consumed.

    BookShelf remains on the M9 continuous-loop path and is excluded here.
    Only repositories with a COMPLETE existing-project Production V1 run are considered,
    unless an explicit repository filter is provided.
    """
    state_dir = Path(state_dir)
    ledger = load_consumption_ledger(state_dir / "completion-feedback-consumptions.json")
    complete_repos = {
        run.get("repository")
        for _path, run in _load_runs(state_dir)
        if run.get("state") == "COMPLETE" and run.get("run_type") == "existing-project" and isinstance(run.get("repository"), str)
    }
    results = []
    claims_root = Path(kit_state_root) / "write-claims"
    if not claims_root.exists():
        return results
    for claim_path in sorted(claims_root.glob("*/issue-*/claim.json")):
        repo_key = claim_path.parts[-3]
        if "--" not in repo_key:
            continue
        repo = repo_key.replace("--", "/", 1)
        if repository and repo != repository:
            continue
        if not repository:
            if repo == BOOKSHELF_REPOSITORY:
                continue
            if repo not in complete_repos:
                continue
        try:
            claim = _read_json(claim_path)
        except Exception:
            continue
        if claim.get("state") != "merged":
            continue
        try:
            issue_number = int(claim_path.parent.name.split("-", 1)[1])
        except ValueError:
            continue
        pr_number = claim.get("pullRequestNumber")
        merge_sha = claim.get("mergedCommitSha") or claim.get("commitSha") or claim.get("headSha")
        already = False
        for item in ledger.get("consumptions") or []:
            if item.get("repository") == repo and item.get("issue_number") == issue_number:
                already = True
                break
            if (
                item.get("repository") == repo
                and item.get("pull_request_number") == pr_number
                and merge_sha
                and item.get("merge_sha") == merge_sha
            ):
                already = True
                break
        if already:
            continue
        results.append(
            {
                "repository": repo,
                "issue_number": issue_number,
                "pull_request_number": pr_number,
                "merge_sha": merge_sha,
                "claim_path": str(claim_path),
            }
        )
    return results


def discover_merge_invalidations(*, kit_state_root):
    """Observe merge_blocked / head-sha-changed interactions without reusing stale approvals."""
    root = Path(kit_state_root)
    found = []
    for path in root.glob("**/interactions/**/*.json"):
        try:
            payload = _read_json(path)
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        state = payload.get("state")
        reason = payload.get("reasonCode") or (payload.get("details") or {}).get("reasonCode")
        if state == "merge_blocked" or reason == "head-sha-changed":
            found.append(
                {
                    "path": str(path),
                    "state": state,
                    "reason_code": reason,
                    "repository": payload.get("repository") or payload.get("repoFullName"),
                    "issue_number": payload.get("issueNumber"),
                    "pull_request_number": payload.get("pullRequestNumber") or payload.get("prNumber"),
                    "reviewed_head_sha": payload.get("reviewedHeadSha"),
                }
            )
    return found


def _load_runs(state_dir):
    runs = []
    for path in Path(state_dir).glob("production-v1-run-*-state.json"):
        try:
            runs.append((path, load_state(path)))
        except Exception:
            continue
    return runs


def _active_human_wait(state_dir):
    for path, run in _load_runs(state_dir):
        state = run.get("state") or ""
        if state in TERMINAL_STATES:
            continue
        if any(state.startswith(prefix) for prefix in WAITING_HUMAN_PREFIXES) or state in {
            "WAITING_PRODUCT_DECISION",
            "WAITING_ISSUE_READY_DECISION",
            "WAITING_AGENT_READY_CONFIRMATION",
            "WAITING_WRITE_APPROVAL",
            "WAITING_FINAL_MERGE",
        }:
            return {"path": str(path), "run_id": run.get("run_id"), "state": state, "repository": run.get("repository")}
    loop_state = load_loop_state(state_dir)
    if loop_state.get("state") == LOOP_WAITING_PRODUCT_DECISION and loop_state.get("pending_decision"):
        pending = loop_state["pending_decision"]
        if pending.get("telegram_send_state") == "sent":
            return {
                "path": "continuous-loop",
                "run_id": pending.get("run_id"),
                "state": LOOP_WAITING_PRODUCT_DECISION,
                "repository": pending.get("repository"),
            }
    # Pending product Telegram already delivered.
    ledger_file = Path(state_dir) / "production-v1-telegram-notification-ledger.json"
    for gate in ("product", "issue_ready"):
        for item in find_notifications(ledger_file, gate=gate):
            if item.get("status") == "pending":
                return {
                    "path": "telegram-ledger",
                    "run_id": item.get("run_id"),
                    "state": f"WAITING_TELEGRAM_{gate.upper()}",
                    "repository": item.get("repository"),
                    "decision_id": item.get("decision_id"),
                }
    return None


def classify_offpath_conditions(observations):
    """Turn raw observations into classified off-path conditions.

    A pending human decision is a healthy no-op only for that repository.
    Other products may still need auto-recovery (e.g. completion feedback).
    """
    conditions = []
    human_wait = observations.get("human_wait")
    wait_repo = (human_wait or {}).get("repository") if isinstance(human_wait, dict) else None

    scanner = observations.get("scanner") or {}
    if not scanner.get("healthy"):
        reason = scanner.get("reason")
        if reason in {"fleet-scanner-not-loaded"} and scanner.get("config_ok") and FLEET_SCANNER_PLIST.exists():
            classification = AUTO_RECOVERABLE
        elif reason in {"fleet-scanner-last-exit-nonzero"} and scanner.get("config_ok"):
            classification = AUTO_RECOVERABLE
        else:
            classification = HUMAN_RECOVERY_REQUIRED
        conditions.append(
            {
                "code": "scanner_unhealthy",
                "classification": classification,
                "detail": scanner,
            }
        )

    loop = observations.get("loop") or {}
    if loop.get("state") == LOOP_BLOCKED:
        reason = loop.get("block_reason") or ""
        if reason in {AMBIGUOUS_IDENTITY_REASON, NON_BOOKSHELF_LOOP_DEFER_REASON} or "ambiguous repository identity" in reason:
            identity = observations.get("identity") or {}
            if identity.get("count") == 1:
                classification = AUTO_RECOVERABLE
            else:
                classification = HUMAN_RECOVERY_REQUIRED
            conditions.append(
                {
                    "code": "continuous_loop_blocked_identity",
                    "classification": classification,
                    "detail": {"block_reason": reason, "identity": identity},
                }
            )
        else:
            conditions.append(
                {
                    "code": "continuous_loop_blocked",
                    "classification": HUMAN_RECOVERY_REQUIRED,
                    "detail": {"block_reason": reason},
                }
            )

    for item in observations.get("unconsumed_completions") or []:
        if wait_repo and item.get("repository") == wait_repo:
            continue
        conditions.append(
            {
                "code": "completion_feedback_missing",
                "classification": AUTO_RECOVERABLE,
                "detail": item,
            }
        )

    for item in observations.get("merge_invalidations") or []:
        if wait_repo and item.get("repository") == wait_repo:
            continue
        conditions.append(
            {
                "code": "merge_approval_invalidated",
                "classification": AUTO_RECOVERABLE,
                "detail": item,
            }
        )

    if not conditions:
        if human_wait:
            conditions.append(
                {
                    "code": "pending_human_decision",
                    "classification": HEALTHY_NOOP,
                    "detail": human_wait,
                }
            )
        else:
            conditions.append({"code": "healthy", "classification": HEALTHY_NOOP, "detail": {}})
    return conditions


def build_recovery_decision_context(*, incident_key, repository, reason, stage, last_completed, candidates=None):
    decision_id = require_m8_callback_decision_id(
        sanitize_m8_decision_id(f"DEC-OPR-{incident_key}")[:48]
    )
    product_name = repository.split("/", 1)[-1] if repository else "Product"
    lines = [
        product_name.replace("-", " ").title() if product_name else "Product",
        "",
        "Loopが停止しています。",
        "",
        f"Stage: {stage}",
        f"Reason: {reason}",
        "",
        "Last completed:",
    ]
    if last_completed:
        if last_completed.get("issue_number"):
            lines.append(f"Issue #{last_completed['issue_number']}")
        if last_completed.get("pull_request_number"):
            lines.append(f"PR #{last_completed['pull_request_number']} MERGED")
    else:
        lines.append("(unknown)")
    lines.extend(["", "Automation:", "automatic recovery was not safe", ""])
    if candidates:
        lines.append("Identity candidates:")
        for item in candidates[:5]:
            lines.append(f"- {item.get('repository')}")
        lines.append("")
    lines.extend(
        [
            "Actions:",
            "[🔄 再照合] re-run recovery watcher once",
            "[⏹ 停止] keep loop stopped until operator intervention",
        ]
    )
    return {
        "decision_id": decision_id,
        "decision_type": "continuous_loop_recovery",
        "run_id": f"opr-{incident_key}",
        "source_run": f"opr-{incident_key}",
        "work_item_id": f"OFFPATH-{incident_key}",
        "trial_id": f"opr-{incident_key}",
        "observed_at": _now_iso(),
        "repository": {"full_name": repository} if repository else None,
        "approval_summary": lines,
        "target": {
            "track": "recovery",
            "repository": repository or "unknown/unknown",
            "incident_id": incident_key,
        },
        "incident_key": incident_key,
        "reason": reason,
        "stage": stage,
    }


def build_recovery_button_presentation(context):
    decision_id = require_m8_callback_decision_id(context.get("decision_id"))
    return {
        "blocks": [
            {
                "type": "buttons",
                "buttons": [
                    {"label": "🔄 再照合", "value": m8_callback_value("approve", decision_id), "style": "success"},
                    {"label": "⏹ 停止", "value": m8_callback_value("reject", decision_id), "style": "danger"},
                ],
            }
        ]
    }


def send_recovery_telegram(context, *, target=None, sender=None):
    """Send the recovery decision to the current authority transport (name kept for callers)."""
    target = (target or resolve_telegram_target()) if telegram_target_required() else None
    text = "\n".join(context.get("approval_summary") or [])
    if sender is not None:
        return sender(context, target=target, text=text)
    return send_prompt_via_openclaw(
        text,
        target=target,
        presentation=build_recovery_button_presentation(context),
    )


def reissue_recovery_decision(state_dir, prior, *, sender=None, authority=None, now=None):
    """Keep a still-observed incident's pending recovery decision actionable on the authority transport."""
    decision_id = prior.get("decision_id")
    if not decision_id or decision_recorded(state_dir, decision_id):
        return {"result": "decision-recorded"}
    notification = active_notification(state_dir, gate="recovery", decision_id=decision_id)
    if notification is None:
        return {"result": "no-active-card"}
    authority = load_authority() if authority is None else authority
    reason = reissue_reason(notification, authority=authority, now=now)
    if reason is None:
        enforce_single_active_card(state_dir, notification)
        return {"result": "active"}
    try:
        context = _read_json(notification.get("pending_context_path"))
    except (OSError, TypeError, json.JSONDecodeError):
        context = None
    if not isinstance(context, dict) or context.get("decision_id") != decision_id:
        return {"result": "blocked", "reason": "context-mismatch", "decision_id": decision_id}
    text = "\n".join(context.get("approval_summary") or [])
    try:
        return reissue_notification(
            state_dir,
            notification,
            text=text,
            presentation=build_recovery_button_presentation(context),
            reason=reason,
            send=lambda _text, _presentation: send_recovery_telegram(context, sender=sender),
            now=now,
        )
    except (LiveTrialError, OffpathRecoveryError, HumanDecisionReissueError) as exc:
        return {"result": "failed", "reason": reason, "decision_id": decision_id, "error": str(exc)}


def observe_offpath(
    *,
    root=ROOT,
    state_dir=DEFAULT_STATE_DIR,
    kit_state_root=DEFAULT_KIT_STATE_ROOT,
    fleet_registry_path=None,
    runner=subprocess.run,
    repository=None,
):
    state_dir = resolve_state_dir(state_dir)
    loop_state = load_loop_state(state_dir)
    scanner = observe_fleet_scanner_health(runner=runner)
    identity = resolve_repository_identity_candidates(
        root=root,
        state_dir=state_dir,
        kit_state_root=kit_state_root,
        fleet_registry_path=fleet_registry_path,
    )
    unconsumed = discover_unconsumed_completions(
        kit_state_root=kit_state_root,
        state_dir=state_dir,
        repository=repository,
    )
    merge_invalidations = discover_merge_invalidations(kit_state_root=kit_state_root)
    human_wait = _active_human_wait(state_dir)
    observations = {
        "observed_at": _now_iso(),
        "scanner": scanner,
        "loop": {
            "state": loop_state.get("state"),
            "block_reason": loop_state.get("block_reason"),
            "pending_decision": loop_state.get("pending_decision"),
        },
        "identity": identity,
        "unconsumed_completions": unconsumed,
        "merge_invalidations": merge_invalidations,
        "human_wait": human_wait,
    }
    conditions = classify_offpath_conditions(observations)
    observations["conditions"] = conditions
    return observations


def _clear_identity_block(state_dir):
    loop_state = load_loop_state(state_dir)
    reason = loop_state.get("block_reason") or ""
    if loop_state.get("state") != LOOP_BLOCKED:
        return {"cleared": False, "reason": "not-blocked"}
    if reason in {AMBIGUOUS_IDENTITY_REASON, NON_BOOKSHELF_LOOP_DEFER_REASON} or "ambiguous repository identity" in reason:
        loop_state["state"] = "IDLE"
        loop_state["block_reason"] = None
        save_loop_state(state_dir, loop_state)
        return {"cleared": True, "prior_reason": reason}
    return {"cleared": False, "reason": "block-reason-not-identity"}


def recover_once(
    observations,
    *,
    root=ROOT,
    state_dir=DEFAULT_STATE_DIR,
    kit_state_root=DEFAULT_KIT_STATE_ROOT,
    dry_run=True,
    send_telegram=False,
    runner=subprocess.run,
    cfb_runner=None,
    telegram_sender=None,
):
    """Apply one recovery pass. Never infinite-retries; receipts gate repeats."""
    state_dir = resolve_state_dir(state_dir)
    ledger_path = state_dir / DEFAULT_RECOVERY_LEDGER
    ledger = load_recovery_ledger(ledger_path)
    actions = []
    telegram_sent = None
    stop_for_human = False

    for condition in observations.get("conditions") or []:
        code = condition["code"]
        classification = condition["classification"]
        detail = condition.get("detail") or {}

        if classification == HEALTHY_NOOP:
            actions.append({"kind": "noop", "condition": code, "classification": classification})
            continue

        if code == "scanner_unhealthy" and classification == AUTO_RECOVERABLE:
            action_key = f"scanner-restart:{detail.get('reason')}"
            if _action_done(ledger, action_key):
                actions.append({"kind": "scanner_restart", "status": "already-attempted", "action_key": action_key})
                continue
            if dry_run:
                actions.append({"kind": "scanner_restart", "status": "dry-run", "action_key": action_key, "plan": "restart once"})
                continue
            result = restart_fleet_scanner_once(runner=runner)
            _record_action(
                ledger_path,
                {
                    "action_key": action_key,
                    "kind": "scanner_restart",
                    "ok": result.get("ok"),
                    "result": result,
                    "incident_key": action_key,
                },
            )
            actions.append({"kind": "scanner_restart", "status": "applied" if result.get("ok") else "failed", "result": result})
            if not result.get("ok"):
                classification = HUMAN_RECOVERY_REQUIRED
                condition = {
                    "code": "scanner_restart_failed",
                    "classification": HUMAN_RECOVERY_REQUIRED,
                    "detail": result,
                }
            else:
                continue

        if code == "continuous_loop_blocked_identity" and classification == AUTO_RECOVERABLE:
            action_key = "clear-identity-block+cfb-route"
            if _action_done(ledger, action_key + ":cleared"):
                actions.append({"kind": "identity_reconcile", "status": "already-cleared"})
            elif dry_run:
                actions.append(
                    {
                        "kind": "identity_reconcile",
                        "status": "dry-run",
                        "plan": "clear BookShelf-loop BLOCKED; route unique repo to completion feedback",
                        "repository": (detail.get("identity") or {}).get("unique"),
                    }
                )
            else:
                cleared = _clear_identity_block(state_dir)
                _record_action(
                    ledger_path,
                    {"action_key": action_key + ":cleared", "kind": "identity_block_cleared", "result": cleared},
                )
                actions.append({"kind": "identity_reconcile", "status": "cleared", "result": cleared})

        if code == "completion_feedback_missing" and classification == AUTO_RECOVERABLE:
            repo = detail.get("repository")
            issue_number = detail.get("issue_number")
            action_key = f"cfb:{repo}#{issue_number}"
            if _action_done(ledger, action_key):
                actions.append({"kind": "completion_feedback", "status": "already-kicked", "action_key": action_key})
                continue
            if dry_run:
                # Preview CFB semantic without mutation.
                preview = None
                try:
                    runner_fn = cfb_runner or run_completion_feedback_bridge
                    preview = runner_fn(
                        repository=repo,
                        issue_number=issue_number,
                        root=root,
                        state_dir=state_dir,
                        kit_state_root=kit_state_root,
                        dry_run=True,
                        send_telegram=False,
                    )
                except CompletionFeedbackError as exc:
                    preview = {"result": "error", "error": str(exc), "reason_code": getattr(exc, "code", None)}
                actions.append(
                    {
                        "kind": "completion_feedback",
                        "status": "dry-run",
                        "action_key": action_key,
                        "preview": {
                            "result": (preview or {}).get("result"),
                            "error": (preview or {}).get("error"),
                            "reason_code": (preview or {}).get("reason_code"),
                            "completion_semantics": (preview or {}).get("completion_semantics"),
                            "next_slice": ((preview or {}).get("next_slice") or {}).get("title")
                            if isinstance((preview or {}).get("next_slice"), dict)
                            else None,
                            "decision_id": ((preview or {}).get("decision") or {}).get("decision_id"),
                        },
                    }
                )
                continue
            hold = completion_feedback_hold(state_dir)
            if hold:
                actions.append(
                    {
                        "kind": "completion_feedback",
                        "status": "held",
                        "action_key": action_key,
                        "reason": hold.get("reason"),
                    }
                )
                continue
            runner_fn = cfb_runner or run_completion_feedback_bridge
            try:
                result = runner_fn(
                    repository=repo,
                    issue_number=issue_number,
                    root=root,
                    state_dir=state_dir,
                    kit_state_root=kit_state_root,
                    dry_run=not send_telegram,
                    send_telegram=send_telegram,
                )
            except LineageError as exc:
                blocked_key = f"cfb-blocked:{repo}#{issue_number}:{exc.code}"
                _record_action(
                    ledger_path,
                    {
                        "action_key": blocked_key,
                        "kind": "completion_feedback_blocked",
                        "repository": repo,
                        "issue_number": issue_number,
                        "reason_code": exc.code,
                        "evidence": str(exc),
                    },
                )
                actions.append(
                    {
                        "kind": "completion_feedback",
                        "status": "lineage-blocked",
                        "action_key": blocked_key,
                        "reason_code": exc.code,
                        "evidence": str(exc),
                    }
                )
                continue
            _record_action(
                ledger_path,
                {
                    "action_key": action_key,
                    "kind": "completion_feedback",
                    "result": result.get("result"),
                    "decision_id": ((result.get("decision") or {}).get("decision_id")),
                    "telegram": result.get("telegram"),
                },
            )
            actions.append({"kind": "completion_feedback", "status": "applied", "result": result})
            if result.get("result") in {"telegram-decision-sent", "telegram-decision-repaired"}:
                telegram_sent = {
                    "type": "product_decision",
                    "message_id": (result.get("telegram") or {}).get("message_id"),
                    "decision_id": ((result.get("decision") or {}).get("decision_id")),
                }
                stop_for_human = True
                break
            if result.get("result") in {"product_complete", "dependency_blocked"}:
                actions.append({"kind": "completion_terminal", "semantic": result.get("result"), "result": result})
                continue

        if code == "merge_approval_invalidated" and classification == AUTO_RECOVERABLE:
            action_key = f"merge-invalidate-kick:{detail.get('path')}"
            if _action_done(ledger, action_key):
                actions.append({"kind": "merge_invalidation", "status": "already-kicked"})
                continue
            if dry_run:
                actions.append(
                    {
                        "kind": "merge_invalidation",
                        "status": "dry-run",
                        "plan": "kickstart fleet-scanner once so kit can send fresh Merge Approval; never reuse stale approval",
                    }
                )
                continue
            kick = restart_fleet_scanner_once(runner=runner)
            _record_action(
                ledger_path,
                {"action_key": action_key, "kind": "merge_invalidation_scanner_kick", "result": kick},
            )
            actions.append({"kind": "merge_invalidation", "status": "kicked", "result": kick})
            continue

        if classification == HUMAN_RECOVERY_REQUIRED:
            reason = (detail.get("block_reason") or detail.get("reason") or detail.get("repository") or code or "unknown")[:32]
            reason_slug = machine_token(reason) or f"r{canonical_digest({'code': code, 'reason': reason}, 12)}"
            incident_key = sanitize_m8_decision_id(f"{code[:24]}-{reason_slug}")[:40]
            prior = _incident_notified(ledger, incident_key)
            if prior:
                reissued = None
                if not dry_run and send_telegram:
                    reissued = reissue_recovery_decision(state_dir, prior, sender=telegram_sender)
                if reissued and reissued.get("result") in {"reissued", "redelivered", "failed", "blocked"}:
                    actions.append({"kind": "telegram_recovery", "status": reissued["result"], "incident_key": incident_key, "reissue": reissued})
                else:
                    actions.append({"kind": "telegram_recovery", "status": "already-sent", "incident_key": incident_key})
                stop_for_human = True
                continue
            repository = None
            if isinstance(detail.get("identity"), dict) and detail["identity"].get("unique"):
                repository = detail["identity"]["unique"].get("repository")
            repository = repository or detail.get("repository")
            if not repository:
                identity = observations.get("identity") or {}
                if identity.get("unique"):
                    repository = identity["unique"]["repository"]
                elif (identity.get("candidates") or []):
                    # Do not pick arbitrarily for recovery target; still notify with candidates.
                    repository = None
            last_completed = None
            unconsumed = observations.get("unconsumed_completions") or []
            if unconsumed:
                last_completed = unconsumed[-1]
            elif repository and (observations.get("identity") or {}).get("candidates"):
                for cand in observations["identity"]["candidates"]:
                    if cand["repository"] == repository and cand.get("issues"):
                        last_completed = {
                            "issue_number": cand["issues"][-1],
                            "pull_request_number": cand["pull_requests"][-1] if cand.get("pull_requests") else None,
                        }
            context = build_recovery_decision_context(
                incident_key=incident_key,
                repository=repository or "unknown/unknown",
                reason=detail.get("block_reason") or detail.get("reason") or code,
                stage=code,
                last_completed=last_completed,
                candidates=(observations.get("identity") or {}).get("candidates"),
            )
            if dry_run or not send_telegram:
                actions.append(
                    {
                        "kind": "telegram_recovery",
                        "status": "dry-run" if dry_run else "prepared_not_sent",
                        "incident_key": incident_key,
                        "decision_id": context["decision_id"],
                        "preview": "\n".join(context["approval_summary"][:12]),
                    }
                )
                stop_for_human = True
                continue
            try:
                telegram = send_recovery_telegram(context, sender=telegram_sender)
            except (LiveTrialError, OffpathRecoveryError) as exc:
                actions.append({"kind": "telegram_recovery", "status": "send-failed", "error": str(exc)})
                stop_for_human = True
                continue
            message_id = None
            if isinstance(telegram, dict):
                message_id = telegram.get("messageId") or telegram.get("message_id")
                ref = telegram.get("message_reference") if isinstance(telegram.get("message_reference"), dict) else {}
                message_id = message_id or ref.get("messageId")
            context_path = state_dir / f"production-v1-offpath-recovery-{incident_key}-pending-decision-context.json"
            shared = state_dir / "production-v1-current-pending-decision-context.json"
            _atomic_json(context_path, context)
            _atomic_json(shared, context)
            record_telegram_notification(
                state_dir / "production-v1-telegram-notification-ledger.json",
                gate="recovery",
                run_id=context["run_id"],
                decision_id=context["decision_id"],
                work_item_id=context["work_item_id"],
                repository=repository,
                telegram={"message_id": str(message_id) if message_id else None},
                pending_context_path=str(context_path),
                delivery_reference=telegram if isinstance(telegram, dict) else None,
            )
            _record_action(
                ledger_path,
                {
                    "action_key": f"telegram:{incident_key}",
                    "kind": "telegram_recovery",
                    "incident_key": incident_key,
                    "decision_id": context["decision_id"],
                    "message_id": str(message_id) if message_id else None,
                },
            )
            telegram_sent = {
                "type": "recovery_decision",
                "message_id": str(message_id) if message_id else None,
                "decision_id": context["decision_id"],
            }
            actions.append({"kind": "telegram_recovery", "status": "sent", "telegram": telegram_sent})
            stop_for_human = True
            break

        if classification == TERMINAL_OR_COMPLETE:
            actions.append({"kind": "terminal", "condition": code, "detail": detail})

    return {
        "observed_at": observations.get("observed_at"),
        "conditions": observations.get("conditions"),
        "actions": actions,
        "dry_run": dry_run,
        "telegram": telegram_sent,
        "stop_for_human": stop_for_human,
        "identity": observations.get("identity"),
        "scanner": observations.get("scanner"),
        "human_wait": observations.get("human_wait"),
    }


def offpath_recovery_once(
    *,
    root=ROOT,
    state_dir=DEFAULT_STATE_DIR,
    kit_state_root=DEFAULT_KIT_STATE_ROOT,
    fleet_registry_path=None,
    dry_run=True,
    send_telegram=False,
    repository=None,
    runner=subprocess.run,
    cfb_runner=None,
    telegram_sender=None,
):
    observations = observe_offpath(
        root=root,
        state_dir=state_dir,
        kit_state_root=kit_state_root,
        fleet_registry_path=fleet_registry_path,
        runner=runner,
        repository=repository,
    )
    return recover_once(
        observations,
        root=root,
        state_dir=state_dir,
        kit_state_root=kit_state_root,
        dry_run=dry_run,
        send_telegram=send_telegram,
        runner=runner,
        cfb_runner=cfb_runner,
        telegram_sender=telegram_sender,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description="Production V1.1 generic off-path recovery watcher")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--state-dir", help="runtime state dir; defaults to the canonical state root")
    parser.add_argument("--kit-state-root", default=str(DEFAULT_KIT_STATE_ROOT))
    parser.add_argument("--fleet-registry", default=str(DEFAULT_FLEET_REGISTRY_PATH))
    parser.add_argument("--repository", help="Optional repository filter for completion discovery")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true", help="Persist recoveries (still requires --send-telegram to notify)")
    parser.add_argument("--send-telegram", action="store_true")
    args = parser.parse_args(argv)
    if args.send_telegram and args.dry_run:
        raise SystemExit("cannot combine --dry-run with --send-telegram")
    dry_run = not args.apply and not args.send_telegram
    if args.dry_run:
        dry_run = True
    result = offpath_recovery_once(
        root=args.root,
        state_dir=resolve_state_dir(args.state_dir) if dry_run else prepare_runtime_state(args.state_dir),
        kit_state_root=args.kit_state_root,
        fleet_registry_path=args.fleet_registry,
        dry_run=dry_run,
        send_telegram=args.send_telegram,
        repository=args.repository,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
