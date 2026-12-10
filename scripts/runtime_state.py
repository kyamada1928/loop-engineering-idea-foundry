"""Canonical Production V1 runtime state root.

Mutable Production V1 runtime state (run state, pending gates, decision logs, ledgers,
loop / supervisor bookkeeping) lives outside the git working tree:

    $IDEA_FOUNDRY_STATE_ROOT/production-v1
    $LOOP_ENGINEERING_PRODUCT_STATE_ROOT/production-v1
    $XDG_STATE_HOME/idea-foundry/production-v1
    ~/.local/state/idea-foundry/production-v1

Completion receipts and the per-run generated Issue artifacts (Common Handoff, Issue draft,
Issue preview) are runtime state too; runs reference the latter as ``state:`` refs.
Older runs that still read generated artifacts through ``docs/`` refs get a copy under
``legacy-docs/``, which then takes precedence over the docs file.
``docs/`` keeps design and audit artifacts only.  The legacy ``docs/`` state
directory is accepted as a deprecated alias that resolves to the canonical root; runtime
state is never written there again.  Legacy files are copied (never moved or deleted) by a
fail-closed migration that records a manifest.
"""

import argparse
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from scripts.product_loop_identity import canonical_product_loop_identity, resolve_product_loop_state_root


ROOT = Path(__file__).resolve().parents[1]
LEGACY_STATE_DIR = ROOT / "docs"
STATE_ROOT_ENV = "IDEA_FOUNDRY_STATE_ROOT"
APP_DIR = canonical_product_loop_identity().legacy_state_directory
PRODUCTION_V1_DIR = "production-v1"
LAYOUT_FILENAME = "state-layout.json"
LAYOUT_SCHEMA_VERSION = 1
MIGRATIONS_DIR = "migrations"
MANIFEST_FILENAME = "legacy-docs-manifest.json"
MIGRATION_LOG_FILENAME = "legacy-docs-migration-log.jsonl"
MANIFEST_SCHEMA_VERSION = 1
LOCK_FILENAME = ".state.lock"
DIR_MODE = 0o700
FILE_MODE = 0o600

RUNTIME_STATE_PATTERNS = (
    "production-v1-run-*-state.json",
    "production-v1-current-pending-*-context.json",
    "production-v1-*-pending-decision-context.json",
    "completion-feedback-*-pending-decision-context.json",
    "*-product-decision-prompt.json",
    "*-issue-ready-prompt.json",
    "production-v1-product-decision-callback.json",
    "production-v1-issue-ready-callback.json",
    "production-v1-telegram-notification-ledger.json",
    "production-v1-offpath-recovery-ledger.json",
    "completion-feedback-consumptions.json",
    "m8-telegram-product-decisions-log.json",
    "production-v1-issue-ready-decisions-log.json",
    "production-v1-continuous-loop-state.json",
    "production-v1-pre-implementation-reviews.json",
    "production-v1-replenished-source-opportunities.json",
    "production-v1-issue-ready-scope-supersessions.json",
    "m8-product-decision-invalidations.json",
    "production-v1-completion-feedback-hold.json",
    "completion-feedback-*-issue-*[0-9].json",
)
COMPLETION_RECEIPT_RE = re.compile(r"^completion-feedback-.+-issue-[1-9][0-9]*\.json$")
STATE_REF_PREFIX = "state:"
RUN_ARTIFACTS_DIR = "run-artifacts"
LEGACY_ARTIFACTS_DIR = "legacy-docs"
LEGACY_RUN_ARTIFACT_PATTERNS = (
    "production-v1-run-*-common-handoff.json",
    "production-v1-run-*-issue-draft.json",
    "production-v1-run-*-issue-preview.md",
)
TERMINAL_RUN_STATES = frozenset({"COMPLETE", "BLOCKED"})
_SAFE_KEY_RE = re.compile(r"[^A-Za-z0-9_.-]+")

_LEGACY_ALIAS_WARNED = set()


class RuntimeStateError(Exception):
    pass


class LegacyStateWriteError(RuntimeStateError):
    pass


class StateMigrationError(RuntimeStateError):
    def __init__(self, message, report=None):
        super().__init__(message)
        self.report = report or {}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def state_root(env=None):
    return resolve_product_loop_state_root(env).parent


def production_v1_state_dir(env=None):
    return state_root(env) / PRODUCTION_V1_DIR


def is_runtime_state_name(name):
    return any(fnmatch.fnmatch(name, pattern) for pattern in RUNTIME_STATE_PATTERNS)


def _resolved(path):
    try:
        return Path(path).expanduser().resolve()
    except OSError:
        return Path(os.path.abspath(Path(path).expanduser()))


def is_legacy_state_dir(path):
    if path is None:
        return False
    if not Path(path).is_absolute() and Path(path) == Path("docs"):
        return True
    return _resolved(path) == _resolved(LEGACY_STATE_DIR)


def resolve_state_dir(state_dir=None):
    """Canonical runtime state directory for ``state_dir``.

    ``None`` and the legacy ``docs/`` directory resolve to the canonical root; any other
    explicit directory (tests, isolated tools) is honoured as-is.
    """
    if state_dir is None or str(state_dir) == "":
        return production_v1_state_dir()
    if is_legacy_state_dir(state_dir):
        key = str(_resolved(state_dir))
        if key not in _LEGACY_ALIAS_WARNED:
            _LEGACY_ALIAS_WARNED.add(key)
            print(
                f"runtime-state: legacy state dir {state_dir} is deprecated; using {production_v1_state_dir()}",
                file=sys.stderr,
                flush=True,
            )
        return production_v1_state_dir()
    return Path(state_dir)


def resolve_state_file(path, state_dir=None):
    """Resolve a runtime file reference against the canonical state directory.

    Bare names resolve inside ``state_dir``; legacy ``docs/<runtime file>`` references
    (relative or absolute, e.g. embedded in older ledgers) resolve to the same name in the
    canonical directory.  Other paths are returned unchanged.
    """
    if path is None or str(path) == "":
        return None
    candidate = Path(path)
    base = resolve_state_dir(state_dir)
    if not candidate.is_absolute() and len(candidate.parts) == 1:
        return base / candidate
    if is_runtime_state_name(candidate.name) and is_legacy_state_dir(
        candidate.parent if candidate.is_absolute() else ROOT / candidate.parent
    ):
        return base / candidate.name
    return candidate


def is_completion_receipt_name(name):
    return bool(COMPLETION_RECEIPT_RE.fullmatch(str(name)))


def is_legacy_run_artifact_name(name):
    return any(fnmatch.fnmatch(str(name), pattern) for pattern in LEGACY_RUN_ARTIFACT_PATTERNS)


def completion_receipt_name(product_id, issue_number):
    name = f"completion-feedback-{product_id}-issue-{int(issue_number)}.json"
    if "/" in name or not is_completion_receipt_name(name):
        raise RuntimeStateError(f"invalid completion receipt identity {product_id!r} #{issue_number!r}")
    return name


def state_ref(relative):
    """``state:<path>`` reference to a runtime artifact under the canonical state dir."""
    _state_relative(relative)
    return f"{STATE_REF_PREFIX}{relative}"


def is_state_ref(ref):
    return isinstance(ref, str) and ref.startswith(STATE_REF_PREFIX)


def _state_relative(relative):
    path = PurePosixPath(str(relative))
    if not path.parts or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise RuntimeStateError(f"invalid runtime artifact reference {relative!r}")
    return path


def resolve_artifact_ref(ref, *, root, state_dir=None):
    """Filesystem path for an artifact reference.

    ``state:`` references and legacy ``docs/<runtime file>`` references resolve inside the
    canonical state dir (the legacy docs copy is never read).  A legacy ``docs/`` per-run
    artifact resolves to its migrated ``legacy-docs/`` copy when one exists; anything else
    is repository-relative to ``root``.
    """
    ref = str(ref)
    if is_state_ref(ref):
        return resolve_state_dir(state_dir).joinpath(*_state_relative(ref[len(STATE_REF_PREFIX):]).parts)
    candidate = Path(ref)
    if not candidate.is_absolute() and candidate.parts[:1] == ("docs",) and len(candidate.parts) == 2:
        if is_runtime_state_name(candidate.name):
            return resolve_state_dir(state_dir) / candidate.name
        if is_legacy_run_artifact_name(candidate.name):
            migrated = resolve_state_dir(state_dir) / LEGACY_ARTIFACTS_DIR / candidate.name
            if migrated.is_file():
                return migrated
    return Path(root) / candidate


def artifact_ref_for_path(path, *, root, state_dir=None):
    """Inverse of ``resolve_artifact_ref`` for a resolved artifact path."""
    try:
        return state_ref(_resolved(path).relative_to(_resolved(resolve_state_dir(state_dir))).as_posix())
    except ValueError:
        pass
    try:
        return _resolved(path).relative_to(_resolved(root)).as_posix()
    except ValueError as exc:
        raise RuntimeStateError(f"artifact {path} is neither repository-relative nor runtime state") from exc


def _key_token(value):
    value = str(value or "")
    token = _SAFE_KEY_RE.sub("-", value).strip("-._")
    if token == value and 0 < len(token) <= 64:
        return token
    return f"{token[:40] or 'x'}-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:10]}"


def run_artifact_refs(run):
    """Per-run generated Issue artifact refs, keyed by canonical product and run identity."""
    base = f"{RUN_ARTIFACTS_DIR}/{_key_token(run.get('product_id') or 'unknown-product')}/{_key_token(run['run_id'])}"
    return {
        "common_handoff": state_ref(f"{base}/common-handoff.json"),
        "issue_draft": state_ref(f"{base}/issue-draft.json"),
        "issue_preview": state_ref(f"{base}/issue-preview.md"),
    }


def write_state_artifact(path, data, *, state_dir=None):
    """Atomic write of a runtime artifact below the state dir; created directories are 0700."""
    path = Path(path)
    base = resolve_state_dir(state_dir)
    try:
        relative = path.relative_to(base)
    except ValueError as exc:
        raise RuntimeStateError(f"runtime artifact {path} is outside the state dir {base}") from exc
    if not base.exists():
        base.mkdir(mode=DIR_MODE, parents=True)
    directory = base
    for part in relative.parts[:-1]:
        directory = directory / part
        if not directory.exists():
            directory.mkdir(mode=DIR_MODE)
            os.chmod(directory, DIR_MODE)
    return atomic_write_bytes(path, data if isinstance(data, bytes) else data.encode("utf-8"))


def _guard_legacy_write(path):
    path = Path(path)
    if is_runtime_state_name(path.name) and is_legacy_state_dir(path.parent):
        raise LegacyStateWriteError(
            f"refusing to write runtime state {path.name} into the legacy docs/ state directory; "
            f"use the canonical state root {production_v1_state_dir()}"
        )


def _fsync_dir(directory):
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_bytes(path, data):
    """Durable atomic replace: unique temp file (0600) + fsync + rename + directory fsync."""
    path = Path(path)
    _guard_legacy_write(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, FILE_MODE)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    _fsync_dir(path.parent)
    return path


def atomic_write_text(path, text):
    return atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path, payload):
    return atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _inside_git_worktree(path):
    current = _resolved(path)
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def ensure_state_dir(state_dir=None):
    """Create the canonical runtime state directory (0700) and its layout marker."""
    state_dir = resolve_state_dir(state_dir)
    canonical = _resolved(state_dir) == _resolved(production_v1_state_dir())
    if canonical:
        worktree = _inside_git_worktree(state_dir.parent if not state_dir.exists() else state_dir)
        if worktree is not None:
            raise RuntimeStateError(f"runtime state root must be outside git working trees (found {worktree})")
        _reject_divergent_default_root()
    state_dir.mkdir(parents=True, exist_ok=True)
    for directory in (state_dir.parent, state_dir) if canonical else (state_dir,):
        os.chmod(directory, DIR_MODE)
    marker = state_dir / LAYOUT_FILENAME
    if not marker.exists():
        atomic_write_json(
            marker,
            {
                "schema_version": LAYOUT_SCHEMA_VERSION,
                "layout": "production-v1/flat",
                "created_at": _now_iso(),
            },
        )
    return state_dir


def _reject_divergent_default_root():
    if (
        os.environ.get(STATE_ROOT_ENV)
        or os.environ.get("LOOP_ENGINEERING_PRODUCT_STATE_ROOT")
        or not os.environ.get("XDG_STATE_HOME")
    ):
        return
    default = production_v1_state_dir({"HOME": str(Path.home())})
    current = production_v1_state_dir()
    if _resolved(default) == _resolved(current):
        return
    if (default / LAYOUT_FILENAME).exists() and not (current / LAYOUT_FILENAME).exists():
        raise RuntimeStateError(
            f"XDG_STATE_HOME selects {current} but runtime state already lives in {default}; "
            f"set {STATE_ROOT_ENV} or LOOP_ENGINEERING_PRODUCT_STATE_ROOT explicitly to avoid split-brain"
        )


@contextmanager
def state_lock(state_dir):
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / LOCK_FILENAME
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, FILE_MODE)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _validate_runtime_document(name, data):
    if name.startswith(f"{LEGACY_ARTIFACTS_DIR}/") and name.endswith(".md"):
        try:
            return data.decode("utf-8"), None
        except UnicodeDecodeError:
            return None, "invalid UTF-8 text"
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid JSON: {exc.__class__.__name__}"
    if not isinstance(payload, (dict, list)):
        return None, "runtime document must be a JSON object or array"
    if isinstance(payload, dict) and "schema_version" in payload and not isinstance(payload["schema_version"], int):
        return None, "schema_version must be an integer"
    if fnmatch.fnmatch(name, "production-v1-run-*-state.json"):
        if not isinstance(payload, dict) or not payload.get("run_id") or not payload.get("state"):
            return None, "run state requires run_id and state"
    if is_completion_receipt_name(name):
        error = completion_receipt_error(name, payload)
        if error:
            return None, error
    return payload, None


def completion_receipt_error(name, payload):
    if not isinstance(payload, dict) or payload.get("artifact_type") != "completion_feedback_receipt":
        return "completion receipt requires artifact_type completion_feedback_receipt"
    identity = payload.get("identity") if isinstance(payload.get("identity"), dict) else {}
    if not identity.get("product_id") or not isinstance(identity.get("issue_number"), int):
        return "completion receipt requires identity.product_id and identity.issue_number"
    if name != completion_receipt_name(identity["product_id"], identity["issue_number"]):
        return "completion receipt name does not match its identity"
    if not isinstance(payload.get("decision_id"), str) or not payload["decision_id"]:
        return "completion receipt requires decision_id"
    return None


def load_manifest(state_dir):
    path = Path(state_dir) / MIGRATIONS_DIR / MANIFEST_FILENAME
    if not path.exists():
        return {"schema_version": MANIFEST_SCHEMA_VERSION, "entries": {}}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), dict):
        raise StateMigrationError("legacy migration manifest is malformed")
    return payload


def _legacy_runtime_files(legacy_dir):
    legacy_dir = Path(legacy_dir)
    if not legacy_dir.is_dir():
        return []
    return sorted(
        path for path in legacy_dir.iterdir() if path.is_file() and not path.name.startswith(".") and is_runtime_state_name(path.name)
    )


def _legacy_docs_artifact_name(ref):
    if not isinstance(ref, str):
        return None
    path = PurePosixPath(ref)
    if len(path.parts) == 2 and path.parts[0] == "docs" and is_legacy_run_artifact_name(path.name):
        return path.name
    return None


def _run_documents(state_dir, legacy_dir):
    seen = set()
    for directory in (Path(state_dir), Path(legacy_dir)):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("production-v1-run-*-state.json")):
            if path.name in seen:
                continue
            seen.add(path.name)
            try:
                run = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(run, dict):
                yield run


def _referenced_legacy_run_artifacts(legacy_dir, state_dir):
    """Generated per-run artifacts in docs/ that a run still reads.

    Only non-terminal runs (gates in progress) and slice-chain runs (``lineage``, read by the
    next Completion Feedback) count; historical runs keep reading their tracked docs files.
    """
    legacy_dir = Path(legacy_dir)
    names = set()
    for run in _run_documents(state_dir, legacy_dir):
        if run.get("state") in TERMINAL_RUN_STATES and not run.get("lineage"):
            continue
        artifact_refs = run.get("artifact_refs") if isinstance(run.get("artifact_refs"), dict) else {}
        source_refs = run.get("source_artifact_refs") if isinstance(run.get("source_artifact_refs"), list) else []
        names.update(name for name in map(_legacy_docs_artifact_name, [*artifact_refs.values(), *source_refs]) if name)
    return [(f"{LEGACY_ARTIFACTS_DIR}/{name}", legacy_dir / name) for name in sorted(names) if (legacy_dir / name).is_file()]


def _legacy_sources(legacy_dir, state_dir):
    return [(path.name, path) for path in _legacy_runtime_files(legacy_dir)] + _referenced_legacy_run_artifacts(legacy_dir, state_dir)


def plan_legacy_migration(legacy_dir, state_dir):
    """Classify every legacy runtime file without writing anything."""
    state_dir = Path(state_dir)
    manifest = load_manifest(state_dir)
    entries = manifest["entries"]
    plan = []
    for name, source in _legacy_sources(legacy_dir, state_dir):
        data = source.read_bytes()
        source_sha = _sha256_bytes(data)
        item = {"name": name, "source_path": str(source), "source_sha256": source_sha}
        recorded = entries.get(name)
        if recorded:
            if recorded.get("source_sha256") == source_sha:
                item["outcome"] = "already-migrated"
            elif source_sha in (recorded.get("diverged_source_sha256") or []):
                item["outcome"] = "legacy-diverged-known"
            else:
                item["outcome"] = "legacy-diverged"
                item["reason"] = "legacy copy changed after migration (checkout or stale writer); canonical state is authoritative"
            plan.append(item)
            continue
        payload, error = _validate_runtime_document(name, data)
        if error:
            item["outcome"] = "invalid"
            item["reason"] = error
            plan.append(item)
            continue
        destination = state_dir / name
        if not destination.exists():
            item["outcome"] = "copy"
        else:
            dest_data = destination.read_bytes()
            item["destination_sha256"] = _sha256_bytes(dest_data)
            if item["destination_sha256"] == source_sha:
                item["outcome"] = "identical"
            else:
                try:
                    equivalent = json.loads(dest_data.decode("utf-8")) == payload
                except (UnicodeDecodeError, json.JSONDecodeError):
                    equivalent = False
                if equivalent:
                    item["outcome"] = "equivalent"
                else:
                    item["outcome"] = "conflict"
                    item["reason"] = "destination exists with different content"
        plan.append(item)
    return plan


def migrate_legacy_state(legacy_dir=None, state_dir=None, *, dry_run=False, now=None):
    """Copy legacy docs/ runtime files into the canonical state dir; fail closed on conflict.

    Per file: source/destination existence, schema validation, content hash, semantic
    equivalence, atomic copy, reread verification and an audit record.  Nothing is copied
    unless every file is safe; destinations are never overwritten; legacy files are kept.
    """
    legacy_dir = Path(legacy_dir) if legacy_dir is not None else LEGACY_STATE_DIR
    state_dir = Path(state_dir) if state_dir is not None else production_v1_state_dir()
    now = now or _now_iso()
    if not dry_run:
        ensure_state_dir(state_dir)
    with state_lock(state_dir) if not dry_run else _null_context():
        plan = plan_legacy_migration(legacy_dir, state_dir)
        blocked = [item for item in plan if item["outcome"] in {"conflict", "invalid"}]
        report = {
            "legacy_dir": str(legacy_dir),
            "state_dir": str(state_dir),
            "dry_run": dry_run,
            "files": plan,
            "counts": _count_outcomes(plan),
        }
        if blocked:
            report["result"] = "blocked"
            if not dry_run:
                _append_migration_log(state_dir, {"at": now, "result": "blocked", "files": blocked})
            raise StateMigrationError(
                "legacy runtime state migration blocked: "
                + ", ".join(f"{item['name']} ({item['outcome']}: {item.get('reason')})" for item in blocked),
                report,
            )
        pending = [item for item in plan if item["outcome"] in {"copy", "identical", "equivalent"}]
        diverged = [item for item in plan if item["outcome"] == "legacy-diverged"]
        if diverged:
            print(
                "runtime-state: ignoring legacy docs/ copies changed after migration: "
                + ", ".join(item["name"] for item in diverged),
                file=sys.stderr,
                flush=True,
            )
        if dry_run or not (pending or diverged):
            report["result"] = "planned" if dry_run else "up-to-date"
            return report
        manifest = load_manifest(state_dir)
        for item in diverged:
            entry = manifest["entries"][item["name"]]
            entry["diverged_source_sha256"] = sorted({*(entry.get("diverged_source_sha256") or []), item["source_sha256"]})
            entry["last_diverged_at"] = now
        for item in pending:
            source = Path(item["source_path"])
            destination = state_dir / item["name"]
            data = source.read_bytes()
            if _sha256_bytes(data) != item["source_sha256"]:
                raise StateMigrationError(f"legacy file {item['name']} changed during migration", report)
            if item["outcome"] == "copy":
                write_state_artifact(destination, data, state_dir=state_dir)
                reread = destination.read_bytes()
                if _sha256_bytes(reread) != item["source_sha256"]:
                    raise StateMigrationError(f"reread verification failed for {item['name']}", report)
                item["destination_sha256"] = item["source_sha256"]
            manifest["entries"][item["name"]] = {
                "source_path": str(source),
                "source_sha256": item["source_sha256"],
                "destination_sha256": item["destination_sha256"],
                "outcome": item["outcome"],
                "migrated_at": now,
            }
        manifest["schema_version"] = MANIFEST_SCHEMA_VERSION
        manifest["updated_at"] = now
        atomic_write_json(state_dir / MIGRATIONS_DIR / MANIFEST_FILENAME, manifest)
        _append_migration_log(
            state_dir,
            {
                "at": now,
                "result": "migrated" if pending else "legacy-diverged",
                "files": [
                    {key: item.get(key) for key in ("name", "outcome", "source_sha256", "destination_sha256")}
                    for item in [*pending, *diverged]
                ],
            },
        )
        report["result"] = "migrated" if pending else "up-to-date"
        return report


@contextmanager
def _null_context():
    yield


def _count_outcomes(plan):
    counts = {}
    for item in plan:
        counts[item["outcome"]] = counts.get(item["outcome"], 0) + 1
    return counts


def _append_migration_log(state_dir, record):
    path = Path(state_dir) / MIGRATIONS_DIR / MIGRATION_LOG_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_bytes() if path.exists() else b""
    atomic_write_bytes(path, existing + (json.dumps(record, sort_keys=True) + "\n").encode("utf-8"))


def prepare_runtime_state(state_dir=None, *, legacy_dir=None):
    """Resolve the state dir; for the canonical root, create it and run the legacy migration."""
    resolved = resolve_state_dir(state_dir)
    if _resolved(resolved) != _resolved(production_v1_state_dir()):
        return resolved
    ensure_state_dir(resolved)
    migrate_legacy_state(legacy_dir if legacy_dir is not None else LEGACY_STATE_DIR, resolved)
    return resolved


def semantic_snapshot(state_dir):
    """Hashes plus run-level semantic fields (no decision payloads, no secrets)."""
    state_dir = Path(state_dir)
    files = {}
    runs = {}
    if state_dir.is_dir():
        for path in sorted(state_dir.iterdir()):
            if not path.is_file() or not is_runtime_state_name(path.name):
                continue
            data = path.read_bytes()
            files[path.name] = _sha256_bytes(data)
            if fnmatch.fnmatch(path.name, "production-v1-run-*-state.json"):
                try:
                    run = json.loads(data.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                runs[path.name] = _run_semantics(run)
    return {"state_dir": str(state_dir), "files": files, "runs": runs}


def _run_semantics(run):
    pending_gate = run.get("pending_gate")
    issue_ready_gate = run.get("issue_ready_gate") if isinstance(run.get("issue_ready_gate"), dict) else {}
    approval = issue_ready_gate.get("approval") if isinstance(issue_ready_gate.get("approval"), dict) else {}
    pending_context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    return {
        "run_id": run.get("run_id"),
        "product_id": run.get("product_id"),
        "proposal_id": run.get("proposal_id"),
        "work_item_id": run.get("work_item_id"),
        "repository": run.get("repository"),
        "state": run.get("state"),
        "pending_gate": pending_gate.get("gate") if isinstance(pending_gate, dict) else pending_gate,
        "external_identities": run.get("external_identities"),
        "human_decisions": run.get("human_decisions"),
        "product_decision_id": pending_context.get("decision_id"),
        "issue_ready_decision_id": issue_ready_gate.get("decision_id"),
        "issue_ready_approval_decision_id": approval.get("decision_id"),
        "block_reason": run.get("block_reason"),
        "transitions": len(run.get("transitions") or []),
        "updated_at": run.get("updated_at"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Production V1 runtime state root and legacy docs/ migration")
    sub = parser.add_subparsers(dest="command", required=True)
    where = sub.add_parser("where")
    where.add_argument("--state-dir")
    migrate = sub.add_parser("migrate")
    migrate.add_argument("--state-dir")
    migrate.add_argument("--legacy-dir", default=str(LEGACY_STATE_DIR))
    migrate.add_argument("--dry-run", action="store_true")
    snapshot = sub.add_parser("snapshot")
    snapshot.add_argument("--state-dir")
    args = parser.parse_args(argv)
    if args.command == "where":
        print(json.dumps({"state_dir": str(resolve_state_dir(args.state_dir)), "legacy_dir": str(LEGACY_STATE_DIR)}, sort_keys=True))
        return 0
    if args.command == "migrate":
        try:
            report = migrate_legacy_state(args.legacy_dir, resolve_state_dir(args.state_dir), dry_run=args.dry_run)
        except StateMigrationError as exc:
            print(json.dumps({"result": "blocked", "error": str(exc), **{k: v for k, v in exc.report.items() if k != "result"}}, indent=2, sort_keys=True))
            return 2
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    print(json.dumps(semantic_snapshot(resolve_state_dir(args.state_dir)), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
