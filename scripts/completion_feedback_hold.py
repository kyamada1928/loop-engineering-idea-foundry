#!/usr/bin/env python3
"""Operator hold for Completion Feedback.

While held, the bridge and the off-path watcher observe completions but never persist
feedback, create runs, or send Product Decision cards.  The hold lives in the runtime
state root and is set/released by an operator; it never edits run state.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.runtime_state import atomic_write_json, prepare_runtime_state, resolve_state_dir


HOLD_FILENAME = "production-v1-completion-feedback-hold.json"


def _now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def hold_path(state_dir):
    return Path(state_dir) / HOLD_FILENAME


def completion_feedback_hold(state_dir):
    """Return the active hold record, or None when Completion Feedback may proceed.

    An unreadable hold file counts as held (fail closed).
    """
    path = hold_path(state_dir)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"held": True, "reason": "hold file unreadable", "path": path.name}
    if not isinstance(payload, dict):
        return {"held": True, "reason": "hold file malformed", "path": path.name}
    return payload if payload.get("held") else None


def set_completion_feedback_hold(state_dir, *, reason, actor="operator", now=None):
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("hold reason is required")
    record = {
        "schema_version": 1,
        "held": True,
        "reason": reason.strip(),
        "actor": actor,
        "held_at": now or _now_iso(),
    }
    atomic_write_json(hold_path(state_dir), record)
    return record


def release_completion_feedback_hold(state_dir, *, actor="operator", now=None):
    previous = completion_feedback_hold(state_dir)
    record = {
        "schema_version": 1,
        "held": False,
        "released_at": now or _now_iso(),
        "actor": actor,
        "previous": previous,
    }
    atomic_write_json(hold_path(state_dir), record)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description="Hold or release Completion Feedback")
    parser.add_argument("--state-dir", help="runtime state dir; defaults to the canonical state root")
    sub = parser.add_subparsers(dest="command", required=True)
    hold = sub.add_parser("hold")
    hold.add_argument("--reason", required=True)
    sub.add_parser("release")
    sub.add_parser("status")
    args = parser.parse_args(argv)
    if args.command == "status":
        state_dir = resolve_state_dir(args.state_dir)
        active = completion_feedback_hold(state_dir)
        print(json.dumps({"held": bool(active), "hold": active}, ensure_ascii=False, indent=2))
        return 0
    state_dir = prepare_runtime_state(args.state_dir)
    if args.command == "hold":
        result = set_completion_feedback_hold(state_dir, reason=args.reason)
    else:
        result = release_completion_feedback_hold(state_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
