import copy
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from scripts.existing_product_evolution import EvidenceBasedBookShelfAdapter, normalize_product_context, shape_proposals
from scripts.opportunity_replenishment import (
    REPLENISHED_CATALOG_FILE,
    replenish_source_opportunities,
    source_proposals_from_catalog,
)
from scripts.production_v1_runner import TERMINAL_STATES, ProductionV1Error, advance_run, create_run, load_state, save_state
from scripts.runtime_state import atomic_write_json, prepare_runtime_state, resolve_state_dir, resolve_state_file


LOOP_IDLE = "IDLE"
LOOP_PREPARING_NEXT_RUN = "PREPARING_NEXT_RUN"
LOOP_WAITING_PRODUCT_DECISION = "WAITING_PRODUCT_DECISION"
LOOP_ACTIVE_RUN = "ACTIVE_RUN"
LOOP_COOLDOWN = "COOLDOWN"
LOOP_BLOCKED = "BLOCKED"
LOOP_PAUSE_REQUESTED = "PAUSE_REQUESTED"
LOOP_PAUSED = "PAUSED"

LOOP_STATE_FILE = "production-v1-continuous-loop-state.json"
PRE_IMPLEMENTATION_REVIEW_FILE = "production-v1-pre-implementation-reviews.json"
DEFAULT_MAX_CANDIDATE_ATTEMPTS = 3
DUPLICATE_NOT_IMPLEMENTED = "duplicate_stale_not_implemented"
IMPLEMENTED_PROPOSAL_IDS = {"EVO-001", "PV1-EVO-005", "PV1-EVO-006", "PV1-EVO-007"}
IMPLEMENTED_WORK_ITEM_IDS = {"M5-3-BOOKSHELF-EVO-001", "PV1-002-BOOKSHELF-EVO-006", "PV1-003-BOOKSHELF-EVO-007"}
# BookShelf continuous-loop candidate generation is M9-backed and repository-scoped.
# Non-BookShelf COMPLETE runs are handled by the generic completion-feedback path.
BOOKSHELF_REPOSITORY = "kyamada1928/BookShelf"
NON_BOOKSHELF_LOOP_DEFER_REASON = "non-bookshelf repository deferred to completion-feedback continuous path"
AMBIGUOUS_IDENTITY_REASON = "ambiguous repository identity for continuous-loop candidate generation"


class ContinuousLoopError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _atomic_json(path, payload):
    atomic_write_json(path, payload)


def _state_ref(state_dir, ref):
    """Runtime file referenced from loop state; older records embed absolute docs/ paths."""
    resolved = resolve_state_file(ref, state_dir)
    return resolved if resolved.is_absolute() else Path(state_dir) / ref


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _state_path(state_dir):
    return Path(state_dir) / LOOP_STATE_FILE


def load_loop_state(state_dir):
    path = _state_path(state_dir)
    if not path.exists():
        return {
            "schema_version": 1,
            "state": LOOP_IDLE,
            "active_repository": None,
            "completed_run_observations": [],
            "candidate_attempts": 0,
            "pending_decision": None,
            "rejected_decisions": [],
            "deferred_decisions": [],
            "not_implemented_decisions": [],
            "not_selected_proposal_ids": [],
            "implemented_exclusions": sorted(IMPLEMENTED_PROPOSAL_IDS),
            "learning_context": None,
            "cooldown_reason": None,
            "block_reason": None,
            "candidate_cycle_source_run": None,
            "operator_pause": None,
            "updated_at": None,
        }
    payload = _read_json(path)
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ContinuousLoopError("malformed continuous-loop state")
    payload.setdefault("completed_run_observations", [])
    payload.setdefault("candidate_attempts", 0)
    payload.setdefault("pending_decision", None)
    payload.setdefault("rejected_decisions", [])
    payload.setdefault("deferred_decisions", [])
    payload.setdefault("not_implemented_decisions", [])
    payload.setdefault("consumed_decisions", [])
    payload.setdefault("candidate_cycle_source_run", None)
    payload.setdefault("operator_pause", None)
    return payload


def save_loop_state(state_dir, state):
    state = copy.deepcopy(state)
    state["updated_at"] = _now()
    _atomic_json(_state_path(state_dir), state)
    return state


def _json_files(root):
    root = Path(root)
    if not root.exists():
        return []
    return sorted(root.glob("**/*.json"))


def _load_runs(state_dir):
    runs = []
    for path in _json_files(state_dir):
        if path.name in {LOOP_STATE_FILE, REPLENISHED_CATALOG_FILE}:
            continue
        try:
            run = load_state(path)
        except Exception:
            continue
        runs.append((path, run))
    return runs


def _active_runs(state_dir):
    return [(path, run) for path, run in _load_runs(state_dir) if run["state"] not in TERMINAL_STATES]


def _latest_complete_run(state_dir, *, repository=None):
    complete = [
        (path, run)
        for path, run in _load_runs(state_dir)
        if run["state"] == "COMPLETE" and run.get("run_type") == "existing-project"
    ]
    if repository is not None:
        complete = [(path, run) for path, run in complete if run.get("repository") == repository]
    complete.sort(key=lambda item: (item[1].get("updated_at") or item[1].get("created_at") or "", item[1]["run_id"], str(item[0])))
    return complete[-1] if complete else None


def _clear_stale_non_bookshelf_block(loop_state):
    """Clear BLOCKED states caused by non-BookShelf COMPLETE runs hijacking BookShelf loop."""
    reason = loop_state.get("block_reason") or ""
    if loop_state.get("state") != LOOP_BLOCKED:
        return False
    if reason in {AMBIGUOUS_IDENTITY_REASON, NON_BOOKSHELF_LOOP_DEFER_REASON}:
        loop_state["state"] = LOOP_IDLE
        loop_state["block_reason"] = None
        return True
    if "ambiguous repository identity" in reason:
        loop_state["state"] = LOOP_IDLE
        loop_state["block_reason"] = None
        return True
    return False


def _load_m9_context(evidence_root, repository):
    if repository != BOOKSHELF_REPOSITORY:
        raise ContinuousLoopError(NON_BOOKSHELF_LOOP_DEFER_REASON)
    root = Path(evidence_root)
    path = root / "docs/m9-existing-product-learning-context-bookshelf.json"
    portfolio = root / "docs/m9-portfolio-knowledge.json"
    if not path.exists() or not portfolio.exists():
        raise ContinuousLoopError("M9/source evidence is insufficient")
    context = _read_json(path)
    if context.get("repository") != repository or context.get("read_only") is not True:
        raise ContinuousLoopError("M9/source evidence is insufficient")
    return context


def _implemented_lineage_for_run(run):
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    lineage = {run.get("proposal_id"), run.get("work_item_id"), proposal.get("source_proposal_id")}
    return {item for item in lineage if isinstance(item, str) and item}


def _refresh_learning_context(loop_state, m9_context):
    implemented = set(IMPLEMENTED_PROPOSAL_IDS)
    implemented.update(loop_state.get("implemented_exclusions") or [])
    for item in m9_context.get("implemented_improvements") or []:
        implemented.add(item.get("proposal_id"))
        implemented.add(item.get("work_item_id"))
        provenance = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
        if item.get("proposal_id") == "PV1-EVO-008":
            implemented.add("EVO-004")
        if provenance.get("source_artifact") == "docs/production-v1-run-004-state.json":
            implemented.add("EVO-004")
    loop_state["implemented_exclusions"] = sorted(item for item in implemented if item)
    loop_state["learning_context"] = {
        "m9_existing_product_context": "docs/m9-existing-product-learning-context-bookshelf.json",
        "m9_portfolio_knowledge": "docs/m9-portfolio-knowledge.json",
        "implemented_proposal_ids": sorted(item.get("proposal_id") for item in m9_context.get("implemented_improvements") or [] if item.get("proposal_id")),
        "not_selected_proposal_ids": [item.get("proposal_id") for item in m9_context.get("not_selected_improvements") or [] if item.get("proposal_id")],
    }


def _m9_contains_completed_run(m9_context, run):
    lineage = _implemented_lineage_for_run(run)
    for item in m9_context.get("implemented_improvements") or []:
        if item.get("proposal_id") == run.get("proposal_id") and item.get("work_item_id") == run.get("work_item_id"):
            return True
        if item.get("proposal_id") in lineage and item.get("work_item_id") == run.get("work_item_id"):
            return True
    return False


def _bookshelf_product_payload():
    return {
        "product_id": "bookshelf",
        "product_name": "BookShelf",
        "short_description": "iOS app where users create small three-book shelves and encounter public shelves randomly.",
        "target_users": ["unknown: target users are not explicitly identified in repository evidence"],
        "current_capabilities": [
            "Random display of public published shelves",
            "Shelf creation with draft and published states",
            "Google Books API search",
            "Save and unsave shelves",
        ],
        "known_limitations": [
            "Existing shelf editing screen is not implemented",
            "openBD ISBN enrichment is not implemented",
            "Random shelf retrieval uses an MVP client-side shuffle and should move to random_key as volume grows",
            "Admin report review screen is planned but not implemented",
        ],
        "user_feedback": ["M9 feedback confirms not-selected proposals remain eligible unless explicitly rejected."],
        "constraints": ["existing-project evolution only", "no target repository mutation"],
    }


def _proposal_aliases(proposal):
    aliases = {proposal["proposal_id"]}
    problem = proposal.get("problem_opportunity", "").lower()
    change = proposal.get("proposed_change", "").lower()
    if "edit" in problem or "edit" in change:
        aliases.update({"EVO-001", "PV1-EVO-005"})
    if "openbd" in problem or "openbd" in change:
        aliases.add("PV1-EVO-006")
    if "random_key" in problem or "random_key" in change or "random shelf" in problem:
        aliases.update({"EVO-003", "PV1-EVO-007"})
    if "5-book" in problem or "5-book" in change or "five-book" in problem or "five-book" in change:
        aliases.add("EVO-005")
    if proposal.get("source_identity"):
        aliases.add(proposal["source_identity"])
    return aliases


def _exclusion_set(m9_context, loop_state):
    rejected = {item.get("proposal_id") for item in loop_state.get("rejected_decisions") or [] if item.get("proposal_id")}
    rejected.update(item.get("source_proposal_id") for item in loop_state.get("rejected_decisions") or [] if item.get("source_proposal_id"))
    not_implemented_sources = {
        item.get("source_proposal_id")
        for item in loop_state.get("not_implemented_decisions") or []
        if item.get("source_proposal_id")
    }
    implemented = set(IMPLEMENTED_PROPOSAL_IDS)
    implemented.update(loop_state.get("implemented_exclusions") or [])
    implemented.update(item.get("proposal_id") for item in m9_context.get("implemented_improvements") or [] if item.get("proposal_id"))
    implemented.update(item.get("work_item_id") for item in m9_context.get("implemented_improvements") or [] if item.get("work_item_id"))
    implemented.update(item.get("source_proposal_id") for item in loop_state.get("consumed_decisions") or [] if item.get("source_proposal_id"))
    implemented.update(not_implemented_sources)
    return implemented, rejected


def _next_candidate(m9_context, loop_state, *, catalog_path=None, product_repository_path=None):
    context = normalize_product_context(_bookshelf_product_payload())
    opportunities = EvidenceBasedBookShelfAdapter().generate_opportunities(context)
    proposals = shape_proposals(opportunities, context)
    implemented, rejected = _exclusion_set(m9_context, loop_state)
    for proposal in proposals:
        aliases = _proposal_aliases(proposal)
        if aliases & implemented or aliases & rejected:
            continue
        return proposal
    if catalog_path is not None:
        replenished = replenish_source_opportunities(
            repository_path=product_repository_path,
            catalog_path=catalog_path,
            exclusions=implemented | rejected,
            target_user=context["target_users"][0],
        )
        for proposal in source_proposals_from_catalog(replenished["catalog"], exclusions=implemented | rejected):
            aliases = _proposal_aliases(proposal)
            if aliases & implemented or aliases & rejected:
                continue
            return proposal
    raise ContinuousLoopError("no source-backed eligible candidate remains")


def _next_numeric_suffix(latest_run_id):
    match = re.search(r"(\d+)$", latest_run_id or "")
    if not match:
        raise ContinuousLoopError("latest run identity is not incrementable")
    width = len(match.group(1))
    return int(match.group(1)) + 1, width


def _max_existing_run_number(state_dir):
    max_n = 0
    width = 0
    for _path, run in _load_runs(state_dir):
        match = re.search(r"(\d+)$", run.get("run_id") or "")
        if not match:
            continue
        max_n = max(max_n, int(match.group(1)))
        width = max(width, len(match.group(1)))
    return max_n, width


def _ids_for_next_run(state_dir, latest_run):
    latest_next, latest_width = _next_numeric_suffix(latest_run["run_id"])
    max_existing, existing_width = _max_existing_run_number(state_dir)
    number = max(latest_next, max_existing + 1)
    width = max(latest_width, existing_width, 1)
    suffix = f"{number:0{width}d}"
    return {
        "run_id": re.sub(r"\d+$", suffix, latest_run["run_id"]),
        "proposal_prefix": f"PV1-EVO-{number + 4:03d}",
        "work_item_id": f"PV1-{suffix}-BOOKSHELF-EVO-{number + 4:03d}",
        "decision_id": f"DEC-PV1-{suffix}-PRODUCT-001",
        "doc_suffix": suffix[-3:],
    }


def _prompt_for(run, context):
    proposal = context["proposal"]
    decision_id = context["decision_id"]
    return {
        "schema_version": 1,
        "run_id": run["run_id"],
        "decision_context": context,
        "callback_contract": {
            "approve": f"m8:v1:approve:{decision_id}",
            "reject": f"m8:v1:reject:{decision_id}",
            "defer": f"m8:v1:defer:{decision_id}",
            "trusted_context_source": "pending_decision_context",
        },
        "telegram": {
            "text": "\n".join(
                [
                    "Next BookShelf improvement decision",
                    proposal["title"],
                    f"Value: {proposal['expected_user_value']}",
                    "Approve to draft the Issue path; reject to try another bounded candidate; defer to park without starting work.",
                ]
            )
        },
        "telegram_send_state": "ready_after_persistence",
    }


def _prepare_next_run(state_dir, latest_path, latest_run, loop_state, m9_context, *, sender, product_repository_path=None):
    ids = _ids_for_next_run(state_dir, latest_run)
    state_dir = Path(state_dir)
    run_rel = f"production-v1-run-{ids['doc_suffix']}-state.json"
    if (state_dir / run_rel).exists() or any(run.get("run_id") == ids["run_id"] for _path, run in _load_runs(state_dir)):
        raise ContinuousLoopError(f"next run identity already exists: {ids['run_id']}")
    catalog_path = state_dir / REPLENISHED_CATALOG_FILE
    candidate = _next_candidate(
        m9_context,
        loop_state,
        catalog_path=catalog_path,
        product_repository_path=product_repository_path,
    )
    proposal = copy.deepcopy(candidate)
    proposal["source_proposal_id"] = candidate["proposal_id"]
    proposal["proposal_id"] = ids["proposal_prefix"]
    source_artifacts = [
        "docs/m9-existing-product-learning-context-bookshelf.json",
        "docs/m9-portfolio-knowledge.json",
        str(Path(latest_path).as_posix()),
    ]
    if candidate.get("catalog_origin") == "replenished":
        source_artifacts.append(f"docs/{REPLENISHED_CATALOG_FILE}")
    run = create_run(
        run_id=ids["run_id"],
        run_type="existing-project",
        work_item_id=ids["work_item_id"],
        repository=latest_run["repository"],
        product_id=latest_run.get("product_id") or "bookshelf",
        proposal_id=proposal["proposal_id"],
        source_artifacts=source_artifacts,
    )
    run = advance_run(run)
    context = {
        "decision_id": ids["decision_id"],
        "decision_type": "existing_product_improvement_selection",
        "run_id": run["run_id"],
        "source_run": run["run_id"],
        "completed_source_run": latest_run["run_id"],
        "work_item_id": run["work_item_id"],
        "product": {"product_id": "bookshelf", "name": "BookShelf"},
        "repository": {"full_name": run["repository"]},
        "proposal": proposal,
        "target": {"track": "existing-product", "product_id": "bookshelf", "proposal_id": proposal["proposal_id"], "repository": run["repository"]},
    }
    run["pending_decision_context"] = context
    context_rel = f"production-v1-run-{ids['doc_suffix']}-pending-decision-context.json"
    prompt_rel = f"production-v1-run-{ids['doc_suffix']}-product-decision-prompt.json"
    current_context_rel = "production-v1-current-pending-decision-context.json"
    save_state(run, state_dir / run_rel)
    _atomic_json(state_dir / context_rel, context)
    _atomic_json(state_dir / current_context_rel, context)
    prompt = _prompt_for(run, context)
    _atomic_json(state_dir / prompt_rel, prompt)
    loop_state.update(
        {
            "state": LOOP_WAITING_PRODUCT_DECISION,
            "active_repository": run["repository"],
            "candidate_attempts": int(loop_state.get("candidate_attempts") or 0) + 1,
            "block_reason": None,
            "cooldown_reason": None,
            "pending_decision": {
                "decision_id": ids["decision_id"],
                "run_id": run["run_id"],
                "proposal_id": proposal["proposal_id"],
                "source_proposal_id": proposal["source_proposal_id"],
                "work_item_id": run["work_item_id"],
                "repository": run["repository"],
                "run_state_path": run_rel,
                "pending_context_path": context_rel,
                "current_pending_context_path": current_context_rel,
                "prompt_path": prompt_rel,
                "telegram_send_state": "not_attempted",
            },
        }
    )
    save_loop_state(state_dir, loop_state)
    _attempt_pending_decision_send(state_dir, loop_state, prompt, sender=sender)
    return {"state": loop_state["state"], "pending_decision": loop_state["pending_decision"], "m9": {"consumed": True}}


def _has_delivery_identity(send_result):
    if not isinstance(send_result, dict):
        return False
    for key in ("messageId", "message_id", "id"):
        value = send_result.get(key)
        if isinstance(value, (str, int)) and str(value):
            return True
    return False


def _pending_delivery_transport(pending):
    delivered = pending.get("telegram") if isinstance(pending.get("telegram"), dict) else {}
    return delivered.get("provider") or "telegram"


def _pending_needs_transport_migration(pending, authority=None):
    """A sent pending decision must be reissued when authority moved to another transport."""
    if not isinstance(pending, dict) or pending.get("telegram_send_state") != "sent":
        return False
    from scripts.human_decision_authority import actionable_transport, load_authority

    current = actionable_transport(load_authority() if authority is None else authority)
    return current is not None and current != _pending_delivery_transport(pending)


def _pending_needs_send(pending, authority=None):
    if not isinstance(pending, dict):
        return False
    return pending.get("telegram_send_state") != "sent" or _pending_needs_transport_migration(pending, authority)


def _supersede_pending_delivery(state_dir, pending):
    from scripts.production_v1_telegram_ledger import find_notifications, mark_notification

    ledger = Path(state_dir) / "production-v1-telegram-notification-ledger.json"
    if not ledger.exists():
        return
    for item in find_notifications(ledger, gate="product", decision_id=pending.get("decision_id")):
        if item.get("status") == "pending":
            mark_notification(ledger, item, status="superseded", terminal_reason="replaced_transport_migration")


def _record_pending_notification(state_dir, pending, send_result):
    from scripts.production_v1_telegram_ledger import record_telegram_notification

    message_id = send_result.get("messageId") or send_result.get("message_id") or send_result.get("id")
    record_telegram_notification(
        Path(state_dir) / "production-v1-telegram-notification-ledger.json",
        gate="product",
        run_id=pending.get("run_id"),
        decision_id=pending.get("decision_id"),
        work_item_id=pending.get("work_item_id"),
        proposal_id=pending.get("proposal_id"),
        repository=pending.get("repository"),
        telegram={
            "message_id": str(message_id) if message_id is not None else None,
            "allowed_sender_id": send_result.get("sender_id"),
            "chat_id": send_result.get("chat_id") or send_result.get("sender_id"),
        },
        delivery_reference=send_result,
        pending_context_path=str(
            _state_ref(
                state_dir,
                pending.get("pending_context_path")
                or pending.get("current_pending_context_path")
                or "production-v1-current-pending-decision-context.json",
            )
        ),
        prompt_path=_state_ref(state_dir, pending["prompt_path"]) if pending.get("prompt_path") else None,
    )


def _redeliver_pending_decision(state_dir, loop_state, prompt, *, sender, reason, now=None):
    """Replace an expiring Discord card with a fresh card for the same canonical decision.

    The new card is sent before the old one is closed, so a failed send leaves the
    current card in place; after success exactly one Discord delivery stays pending.
    """
    from scripts.production_v1_telegram_ledger import supersede_discord_deliveries

    pending = loop_state["pending_decision"]
    previous = copy.deepcopy(pending.get("telegram"))
    try:
        send_result = sender(prompt)
        if not _has_delivery_identity(send_result):
            raise ContinuousLoopError("Discord redelivery result lacks durable delivery identity")
    except Exception as exc:
        pending["redelivery_error"] = str(exc)
        save_loop_state(state_dir, loop_state)
        return {"result": "failed", "reason": reason, "error": str(exc)}
    _record_pending_notification(state_dir, pending, send_result)
    supersede_discord_deliveries(
        Path(state_dir) / "production-v1-telegram-notification-ledger.json",
        gate="product",
        run_id=pending.get("run_id"),
        decision_id=pending.get("decision_id"),
        keep_message_id=send_result.get("messageId"),
        replaced_message_id=(previous or {}).get("messageId"),
        now=now,
    )
    pending["telegram"] = send_result
    pending["telegram_send_state"] = "sent"
    pending["superseded_delivery"] = previous
    pending.pop("redelivery_error", None)
    pending.pop("telegram_error", None)
    save_loop_state(state_dir, loop_state)
    return {"result": "redelivered", "reason": reason, "message_id": send_result.get("messageId")}


def _pending_decision_recorded(state_dir, pending):
    if any(_decision_matches(item, pending) for item in _load_decisions(state_dir)):
        return True
    ledger = Path(state_dir) / "production-v1-telegram-notification-ledger.json"
    if not ledger.exists():
        return False
    from scripts.production_v1_telegram_ledger import find_notifications

    return any(
        item.get("status") == "processed"
        for item in find_notifications(ledger, gate="product", decision_id=pending.get("decision_id"))
    )


def maintain_pending_decision_delivery(state_dir, *, sender, authority=None, now=None):
    """Keep an already-delivered pending Product Decision actionable on the authority transport.

    Decision-lifecycle maintenance only: runs even while the loop is paused, never
    creates, consumes or wakes a decision and never prepares a product run.
    """
    from scripts.human_decision_authority import actionable_transport, load_authority
    from scripts.human_decision_transport import decision_fingerprint, discord_redelivery_reason
    from scripts.m8_telegram_live_trial import build_m8_button_presentation

    state_dir = Path(state_dir)
    loop_state = load_loop_state(state_dir)
    pending = loop_state.get("pending_decision")
    if not isinstance(pending, dict):
        return {"result": "no-pending-decision"}
    delivered = pending.get("telegram_send_state") == "sent" or isinstance(pending.get("superseded_delivery"), dict)
    if not delivered:
        return {"result": "not-delivered"}
    if _pending_decision_recorded(state_dir, pending):
        return {"result": "decision-recorded"}
    authority = load_authority() if authority is None else authority
    transport = actionable_transport(authority)
    if transport is None:
        return {"result": "blocked", "reason": authority.get("reason_code") or "authority-invalid"}
    if sender is None:
        return {"result": "no-sender"}
    prompt = _read_json(_state_ref(state_dir, pending["prompt_path"]))
    if pending.get("telegram_send_state") != "sent" or transport != _pending_delivery_transport(pending):
        _attempt_pending_decision_send(state_dir, loop_state, prompt, sender=sender, authority=authority)
        state = loop_state["pending_decision"].get("telegram_send_state")
        return {"result": "reissued" if state == "sent" else "failed", "reason": "transport-migration", "transport": transport}
    reason = discord_redelivery_reason(pending.get("telegram"), now=now)
    if reason is None:
        if transport == "discord":
            from scripts.production_v1_telegram_ledger import supersede_discord_deliveries

            ledger = state_dir / "production-v1-telegram-notification-ledger.json"
            if ledger.exists():
                supersede_discord_deliveries(
                    ledger,
                    gate="product",
                    run_id=pending.get("run_id"),
                    decision_id=pending.get("decision_id"),
                    keep_message_id=(pending.get("telegram") or {}).get("messageId"),
                )
        return {"result": "active"}
    context = prompt.get("decision_context") if isinstance(prompt.get("decision_context"), dict) else {}
    recorded = (pending.get("telegram") or {}).get("fingerprint")
    if recorded and context and recorded != decision_fingerprint(build_m8_button_presentation(context)):
        return {"result": "blocked", "reason": "fingerprint-mismatch"}
    return _redeliver_pending_decision(state_dir, loop_state, prompt, sender=sender, reason=reason, now=now)


def _attempt_pending_decision_send(state_dir, loop_state, prompt, *, sender, authority=None):
    pending = loop_state.get("pending_decision")
    if not pending:
        return loop_state
    if sender is not None and _pending_needs_transport_migration(pending, authority):
        _supersede_pending_delivery(state_dir, pending)
        pending["superseded_delivery"] = pending.get("telegram")
        pending["telegram_send_state"] = "transport_migration_pending"
        save_loop_state(state_dir, loop_state)
    if sender is None:
        pending["telegram_send_state"] = "dry_run_not_sent"
        pending["telegram"] = {"status": "dry_run_not_sent"}
        pending.pop("telegram_error", None)
        save_loop_state(state_dir, loop_state)
        return loop_state
    try:
        send_result = sender(prompt)
        if not _has_delivery_identity(send_result):
            raise ContinuousLoopError("Telegram send result lacks durable delivery identity")
        pending["telegram_send_state"] = "sent"
        pending["telegram"] = send_result
        pending.pop("telegram_error", None)
        _record_pending_notification(state_dir, pending, send_result)
        if send_result.get("provider") == "discord":
            from scripts.production_v1_telegram_ledger import supersede_discord_deliveries

            supersede_discord_deliveries(
                Path(state_dir) / "production-v1-telegram-notification-ledger.json",
                gate="product",
                run_id=pending.get("run_id"),
                decision_id=pending.get("decision_id"),
                keep_message_id=send_result.get("messageId"),
            )
    except Exception as exc:
        pending["telegram_send_state"] = "failed_after_persistence"
        pending["telegram_error"] = str(exc)
    save_loop_state(state_dir, loop_state)
    return loop_state


def _decision_matches(decision, pending):
    return decision.get("decision_id") == pending.get("decision_id") and decision.get("source_run") == pending.get("run_id")


def _load_decisions(state_dir):
    path = Path(state_dir) / "m8-telegram-product-decisions-log.json"
    if not path.exists():
        return []
    payload = _read_json(path)
    return payload if isinstance(payload, list) else []


def _load_pre_implementation_reviews(state_dir):
    path = Path(state_dir) / PRE_IMPLEMENTATION_REVIEW_FILE
    if not path.exists():
        return []
    payload = _read_json(path)
    if not isinstance(payload, list):
        raise ContinuousLoopError("malformed pre-implementation review log")
    return payload


def _review_matches_run(review, run):
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    return (
        review.get("result") == "duplicate"
        and review.get("decision_id") == context.get("decision_id")
        and review.get("run_id") == run.get("run_id")
        and review.get("source_run") == run.get("run_id")
    )


def _matching_pre_implementation_review(run, reviews=None, *, state_dir=None):
    reviews = reviews if reviews is not None else _load_pre_implementation_reviews(state_dir)
    matches = [item for item in reviews if _review_matches_run(item, run)]
    results = {item.get("result") for item in matches}
    if len(results) > 1:
        raise ContinuousLoopError("contradictory pre-implementation review evidence")
    return matches[0] if matches else None


def append_pre_implementation_review(state_dir, review):
    state_dir = Path(state_dir)
    review = copy.deepcopy(review) if isinstance(review, dict) else None
    if not review or review.get("result") != "duplicate":
        raise ContinuousLoopError("pre-implementation review result must be duplicate")
    if review.get("run_id") != review.get("source_run"):
        raise ContinuousLoopError("pre-implementation review run identity mismatch")
    if review.get("product_result") not in {None, "selected"}:
        raise ContinuousLoopError("pre-implementation review product_result must remain selected")
    runs = {item["run_id"]: (path, item) for path, item in _load_runs(state_dir)}
    if review.get("run_id") not in runs:
        raise ContinuousLoopError("pre-implementation review run not found")
    _path, run = runs[review["run_id"]]
    if not _review_matches_run(review, run):
        raise ContinuousLoopError("pre-implementation review decision binding mismatch")
    if run.get("human_decisions", {}).get("product") != "selected":
        raise ContinuousLoopError("pre-implementation review requires a selected product decision")
    existing = _load_pre_implementation_reviews(state_dir)
    for item in existing:
        if item.get("decision_id") == review["decision_id"] and item.get("run_id") == review["run_id"]:
            if item.get("result") != review.get("result"):
                raise ContinuousLoopError("contradictory pre-implementation review evidence")
            return {"append_status": "replayed", "review": item}
    already_duplicate = run["state"] == "BLOCKED" and run.get("human_decisions", {}).get("pre_implementation_review") == "duplicate"
    if not already_duplicate and run["state"] not in {"WAITING_AGENT_READY_CONFIRMATION", "ISSUE_DRAFT_READY"}:
        raise ContinuousLoopError("pre-implementation review is only allowed before Issue creation")
    if run["last_observed_external_state"].get("github_issue") or (run.get("external_identities") or {}).get("github_issue_number"):
        raise ContinuousLoopError("pre-implementation review is not allowed after GitHub Issue exists")
    if run.get("human_decisions", {}).get("agent_ready") == "approved":
        raise ContinuousLoopError("pre-implementation review is not allowed after agent:ready")
    path = state_dir / PRE_IMPLEMENTATION_REVIEW_FILE
    review["product_result"] = "selected"
    review.setdefault("recorded_at", _now())
    existing.append(review)
    _atomic_json(path, existing)
    return {"append_status": "appended", "review": review}


def _record_duplicate_not_implemented(loop_state, run, review):
    loop_state.setdefault("not_implemented_decisions", [])
    decision_id = review.get("decision_id")
    if any(item.get("decision_id") == decision_id and item.get("run_id") == run.get("run_id") for item in loop_state["not_implemented_decisions"]):
        return False
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    proposal_id = run.get("proposal_id") or proposal.get("proposal_id")
    source_proposal_id = proposal.get("source_proposal_id")
    work_item_id = run.get("work_item_id")
    loop_state["not_implemented_decisions"].append(
        {
            "decision_id": decision_id,
            "run_id": run.get("run_id"),
            "proposal_id": proposal_id,
            "source_proposal_id": source_proposal_id,
            "work_item_id": work_item_id,
            "semantics": DUPLICATE_NOT_IMPLEMENTED,
            "product_result": "selected",
            "duplicate_of": copy.deepcopy(review.get("duplicate_of") or {}),
            "recorded_at": _now(),
        }
    )
    exclusions = set(loop_state.get("implemented_exclusions") or [])
    exclusions.update(item for item in (proposal_id, source_proposal_id, work_item_id) if isinstance(item, str) and item)
    duplicate_of = review.get("duplicate_of") if isinstance(review.get("duplicate_of"), dict) else {}
    exclusions.update(item for item in duplicate_of.values() if isinstance(item, str) and item and item != duplicate_of.get("run_id"))
    loop_state["implemented_exclusions"] = sorted(exclusions)
    return True


def _apply_pre_implementation_duplicate(state_dir, loop_state, path, run, review):
    if run.get("state") != "BLOCKED":
        try:
            run = advance_run(run, decisions={"pre_implementation_review": "duplicate"})
        except ProductionV1Error as exc:
            raise ContinuousLoopError(str(exc)) from exc
        if run.get("state") != "BLOCKED" or run.get("human_decisions", {}).get("pre_implementation_review") != "duplicate":
            raise ContinuousLoopError("pre-implementation duplicate did not terminalize")
        run["last_trusted_event"] = {
            "kind": "pre_implementation_review",
            "decision_id": review["decision_id"],
            "result": "duplicate",
            "product_result": "selected",
        }
        save_state(run, path)
    elif run.get("human_decisions", {}).get("pre_implementation_review") != "duplicate":
        raise ContinuousLoopError("blocked run is not a pre-implementation duplicate")
    _record_duplicate_not_implemented(loop_state, run, review)
    save_loop_state(state_dir, loop_state)
    return run


def _harvest_duplicate_not_implemented(state_dir, loop_state):
    reviews = _load_pre_implementation_reviews(state_dir)
    changed = False
    for path, run in _load_runs(state_dir):
        if run.get("state") != "BLOCKED":
            continue
        if run.get("human_decisions", {}).get("pre_implementation_review") != "duplicate":
            continue
        if run.get("human_decisions", {}).get("product") != "selected":
            continue
        review = _matching_pre_implementation_review(run, reviews)
        if not review:
            continue
        if _record_duplicate_not_implemented(loop_state, run, review):
            changed = True
    return changed


def _observation_recorded(loop_state, run_id):
    return any(item.get("run_id") == run_id for item in loop_state.get("completed_run_observations") or [])


def _consume_recorded(loop_state, decision_id):
    return any(item.get("decision_id") == decision_id for item in loop_state.get("consumed_decisions") or [])


def _consumption_from_completed_run(run):
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    decision_id = context.get("decision_id")
    run_id = run.get("run_id")
    proposal_id = run.get("proposal_id") or proposal.get("proposal_id")
    source_proposal_id = proposal.get("source_proposal_id")
    work_item_id = run.get("work_item_id") or context.get("work_item_id")
    if not isinstance(decision_id, str) or not decision_id:
        return None
    if not isinstance(run_id, str) or not run_id:
        return None
    if not isinstance(proposal_id, str) or not proposal_id:
        return None
    if not isinstance(work_item_id, str) or not work_item_id:
        return None
    if context.get("run_id") not in {None, run_id} or context.get("source_run") not in {None, run_id}:
        return None
    if context.get("work_item_id") not in {None, work_item_id}:
        return None
    if proposal.get("proposal_id") not in {None, proposal_id}:
        return None
    return {
        "decision_id": decision_id,
        "run_id": run_id,
        "proposal_id": proposal_id,
        "source_proposal_id": source_proposal_id if isinstance(source_proposal_id, str) and source_proposal_id else None,
        "work_item_id": work_item_id,
    }


def _record_selected_completed_consumption(state_dir, loop_state, run):
    pending_like = _consumption_from_completed_run(run)
    if not pending_like:
        return False
    decisions = [item for item in _load_decisions(state_dir) if _decision_matches(item, pending_like)]
    if not decisions or decisions[-1].get("result") != "selected":
        return False
    changed = False
    lineage = _implemented_lineage_for_run(run)
    current = set(loop_state.get("implemented_exclusions") or [])
    if not lineage <= current:
        loop_state["implemented_exclusions"] = sorted(current | lineage)
        changed = True
    if not _consume_recorded(loop_state, pending_like["decision_id"]):
        loop_state.setdefault("consumed_decisions", []).append(
            {
                "decision_id": pending_like["decision_id"],
                "run_id": pending_like["run_id"],
                "proposal_id": pending_like["proposal_id"],
                "source_proposal_id": pending_like["source_proposal_id"],
                "work_item_id": pending_like["work_item_id"],
                "semantics": "selected_completed",
                "recorded_at": _now(),
            }
        )
        changed = True
    return changed


def _observation_run_path(state_dir, path):
    run_path = Path(path)
    if not run_path.is_absolute():
        run_path = Path(state_dir) / run_path
    return run_path


def _backfill_consumed_completed_runs(state_dir, loop_state):
    changed = False
    for item in loop_state.get("completed_run_observations") or []:
        path = item.get("path")
        if not path:
            continue
        run_path = _observation_run_path(state_dir, path)
        if not run_path.exists():
            continue
        try:
            run = load_state(run_path)
        except Exception:
            continue
        if run.get("state") != "COMPLETE":
            continue
        if item.get("run_id") and run.get("run_id") != item.get("run_id"):
            continue
        if _record_selected_completed_consumption(state_dir, loop_state, run):
            changed = True
    return changed


def _reconcile_completed_pending_run(state_dir, evidence_root, loop_state, pending):
    run_path = _state_ref(state_dir, pending["run_state_path"])
    if not run_path.exists():
        return None
    run = load_state(run_path)
    if run.get("state") != "COMPLETE":
        return None
    decisions = [item for item in _load_decisions(state_dir) if _decision_matches(item, pending)]
    if not decisions or decisions[-1].get("result") != "selected":
        raise ContinuousLoopError("pending completed run lacks exact selected decision evidence")
    context = run.get("pending_decision_context") if isinstance(run.get("pending_decision_context"), dict) else {}
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else {}
    if context.get("decision_id") != pending.get("decision_id"):
        raise ContinuousLoopError("pending completed run decision binding mismatch")
    if run.get("run_id") != pending.get("run_id") or context.get("run_id") != pending.get("run_id") or context.get("source_run") != pending.get("run_id"):
        raise ContinuousLoopError("pending completed run identity mismatch")
    if run.get("work_item_id") != pending.get("work_item_id") or context.get("work_item_id") != pending.get("work_item_id"):
        raise ContinuousLoopError("pending completed run work-item binding mismatch")
    if run.get("proposal_id") != pending.get("proposal_id") or proposal.get("proposal_id") != pending.get("proposal_id"):
        raise ContinuousLoopError("pending completed run proposal binding mismatch")
    if pending.get("source_proposal_id") and proposal.get("source_proposal_id") != pending.get("source_proposal_id"):
        raise ContinuousLoopError("pending completed run source proposal binding mismatch")
    if not run.get("feedback", {}).get("m9_feedback_connected"):
        raise ContinuousLoopError("pending completed run lacks M9 feedback completion evidence")
    m9_context = _load_m9_context(evidence_root, run["repository"])
    if not _m9_contains_completed_run(m9_context, run):
        raise ContinuousLoopError("M9/source evidence is stale for completed pending run")
    if not _observation_recorded(loop_state, run["run_id"]):
        loop_state["completed_run_observations"].append({"run_id": run["run_id"], "path": str(run_path), "observed_at": _now()})
    _record_selected_completed_consumption(state_dir, loop_state, run)
    loop_state["pending_decision"] = None
    _begin_next_candidate_cycle(loop_state, run)
    _refresh_learning_context(loop_state, m9_context)
    save_loop_state(state_dir, loop_state)
    return run_path, run, m9_context


def _begin_next_candidate_cycle(loop_state, completed_run):
    source = completed_run.get("run_id")
    if not isinstance(source, str) or not source:
        raise ContinuousLoopError("completed run identity is missing")
    if loop_state.get("candidate_cycle_source_run") == source:
        return False
    loop_state["candidate_attempts"] = 0
    loop_state["candidate_cycle_source_run"] = source
    if loop_state.get("cooldown_reason") == "max candidate attempts reached":
        loop_state["cooldown_reason"] = None
    return True



def _operator_pause_record(loop_state):
    pause = loop_state.get("operator_pause")
    return pause if isinstance(pause, dict) else None


def _pause_is_active(loop_state):
    pause = _operator_pause_record(loop_state)
    if not pause or not pause.get("requested"):
        return False
    return loop_state.get("state") in {LOOP_PAUSE_REQUESTED, LOOP_PAUSED} or bool(pause.get("paused_at"))


def request_operator_pause(state_dir, *, reason, paused_by, now=None):
    """Request a durable operator pause / maintenance window.

    If a Product Decision is pending, enter PAUSE_REQUESTED and freeze that gate.
    Otherwise enter PAUSED immediately and suppress candidate generation.
    """
    if not isinstance(reason, str) or not reason.strip():
        raise ContinuousLoopError("pause reason is required")
    if not isinstance(paused_by, dict) or not paused_by:
        raise ContinuousLoopError("paused_by authority evidence is required")
    state_dir = Path(state_dir)
    loop_state = load_loop_state(state_dir)
    timestamp = now or _now()
    existing = _operator_pause_record(loop_state) or {}
    resume_token = existing.get("resume_token") or secrets.token_hex(16)
    pause = {
        "requested": True,
        "requested_at": existing.get("requested_at") or timestamp,
        "reason": reason.strip(),
        "paused_by": copy.deepcopy(paused_by),
        "resume_token": resume_token,
        "paused_at": existing.get("paused_at"),
    }
    pending = loop_state.get("pending_decision")
    if isinstance(pending, dict) and pending:
        pause["paused_at"] = None
        loop_state["operator_pause"] = pause
        loop_state["state"] = LOOP_PAUSE_REQUESTED
        save_loop_state(state_dir, loop_state)
        return {"state": LOOP_PAUSE_REQUESTED, "operator_pause": pause, "pending_decision": pending}
    pause["paused_at"] = timestamp
    loop_state["operator_pause"] = pause
    loop_state["state"] = LOOP_PAUSED
    loop_state["pending_decision"] = None
    save_loop_state(state_dir, loop_state)
    return {"state": LOOP_PAUSED, "operator_pause": pause}


def resume_operator_pause(state_dir, *, resume_token, now=None):
    """Clear operator pause and return to IDLE without allocating a candidate."""
    state_dir = Path(state_dir)
    loop_state = load_loop_state(state_dir)
    pause = _operator_pause_record(loop_state)
    if not pause or not pause.get("requested"):
        raise ContinuousLoopError("operator pause is not active")
    expected = pause.get("resume_token")
    if not expected or resume_token != expected:
        raise ValueError("resume_token mismatch")
    loop_state["operator_pause"] = None
    loop_state["state"] = LOOP_IDLE
    loop_state["block_reason"] = None
    loop_state["cooldown_reason"] = None
    save_loop_state(state_dir, loop_state)
    return {"state": LOOP_IDLE, "resumed_at": now or _now()}


def _enter_paused(loop_state, *, timestamp=None):
    pause = _operator_pause_record(loop_state) or {"requested": True, "reason": "operator-pause", "paused_by": {"kind": "system"}}
    pause = copy.deepcopy(pause)
    pause["requested"] = True
    pause["paused_at"] = timestamp or _now()
    if not pause.get("resume_token"):
        pause["resume_token"] = secrets.token_hex(16)
    if not pause.get("requested_at"):
        pause["requested_at"] = pause["paused_at"]
    loop_state["operator_pause"] = pause
    loop_state["state"] = LOOP_PAUSED
    return loop_state



def continuous_loop_once(
    state_dir,
    *,
    evidence_root=None,
    max_candidate_attempts=DEFAULT_MAX_CANDIDATE_ATTEMPTS,
    sender=None,
    product_repository_path=None,
):
    state_dir = resolve_state_dir(state_dir)
    evidence_root = Path(evidence_root) if evidence_root else Path(__file__).resolve().parents[1]
    loop_state = load_loop_state(state_dir)
    if _backfill_consumed_completed_runs(state_dir, loop_state):
        save_loop_state(state_dir, loop_state)
    if _harvest_duplicate_not_implemented(state_dir, loop_state):
        save_loop_state(state_dir, loop_state)
    if loop_state.get("state") == LOOP_PAUSED or (
        _operator_pause_record(loop_state)
        and _operator_pause_record(loop_state).get("requested")
        and _operator_pause_record(loop_state).get("paused_at")
        and not loop_state.get("pending_decision")
    ):
        loop_state["state"] = LOOP_PAUSED
        save_loop_state(state_dir, loop_state)
        return {"state": LOOP_PAUSED, "operator_pause": loop_state.get("operator_pause")}
    active = _active_runs(state_dir)
    # BookShelf continuous-loop ownership is repository-scoped. Other products may
    # have concurrent WAITING_* runs without blocking BookShelf candidate generation.
    bookshelf_active = [(path, run) for path, run in active if run.get("repository") == BOOKSHELF_REPOSITORY]
    if len(bookshelf_active) > 1:
        loop_state["state"] = LOOP_BLOCKED
        loop_state["block_reason"] = "more than one active BookShelf Production V1 run"
        save_loop_state(state_dir, loop_state)
        return {"state": LOOP_BLOCKED, "block_reason": loop_state["block_reason"]}
    if len(bookshelf_active) == 1:
        pending = loop_state.get("pending_decision")
        decisions = [item for item in _load_decisions(state_dir) if pending and _decision_matches(item, pending)]
        if decisions and decisions[-1].get("result") == "rejected":
            path, run = bookshelf_active[0]
            run = advance_run(run, decisions={"product": "rejected"})
            save_state(run, path)
            loop_state["rejected_decisions"].append(
                {
                    "decision_id": pending["decision_id"],
                    "run_id": pending["run_id"],
                    "proposal_id": pending["proposal_id"],
                    "source_proposal_id": pending.get("source_proposal_id"),
                    "semantics": "rejected",
                    "recorded_at": _now(),
                }
            )
            loop_state["pending_decision"] = None
            loop_state["state"] = LOOP_COOLDOWN if loop_state.get("candidate_attempts", 0) >= max_candidate_attempts else LOOP_IDLE
            loop_state["cooldown_reason"] = "max candidate attempts reached" if loop_state["state"] == LOOP_COOLDOWN else None
            save_loop_state(state_dir, loop_state)
            return {"state": loop_state["state"]}
        if decisions and decisions[-1].get("result") == "deferred":
            path, run = bookshelf_active[0]
            run = advance_run(run, decisions={"product": "deferred"})
            save_state(run, path)
            loop_state.setdefault("deferred_decisions", []).append(
                {
                    "decision_id": pending["decision_id"],
                    "run_id": pending["run_id"],
                    "proposal_id": pending["proposal_id"],
                    "source_proposal_id": pending.get("source_proposal_id"),
                    "semantics": "deferred",
                    "recorded_at": _now(),
                }
            )
            loop_state["pending_decision"] = None
            pause = _operator_pause_record(loop_state)
            if pause and pause.get("requested"):
                _enter_paused(loop_state)
            else:
                # DEFER without prior pause still parks generation for maintenance.
                loop_state["operator_pause"] = {
                    "requested": True,
                    "requested_at": _now(),
                    "reason": "product_decision_deferred",
                    "paused_by": {"kind": "decision", "decision_id": pending["decision_id"]},
                    "resume_token": secrets.token_hex(16),
                    "paused_at": _now(),
                }
                loop_state["state"] = LOOP_PAUSED
            save_loop_state(state_dir, loop_state)
            return {"state": LOOP_PAUSED, "operator_pause": loop_state.get("operator_pause")}
        if decisions and decisions[-1].get("result") == "selected":
            path, run = bookshelf_active[0]
            run = advance_run(run, decisions={"product": "selected"})
            save_state(run, path)
            loop_state["state"] = LOOP_ACTIVE_RUN
            loop_state["pending_decision"] = None
            save_loop_state(state_dir, loop_state)
            return {"state": LOOP_ACTIVE_RUN, "run_id": run["run_id"]}
        path, run = bookshelf_active[0]
        review = _matching_pre_implementation_review(run, state_dir=state_dir)
        if review:
            try:
                run = _apply_pre_implementation_duplicate(state_dir, loop_state, path, run, review)
            except ContinuousLoopError as exc:
                loop_state["state"] = LOOP_BLOCKED
                loop_state["block_reason"] = str(exc)
                save_loop_state(state_dir, loop_state)
                return {"state": LOOP_BLOCKED, "block_reason": str(exc)}
            return continuous_loop_once(
                state_dir,
                evidence_root=evidence_root,
                max_candidate_attempts=max_candidate_attempts,
                sender=sender,
                product_repository_path=product_repository_path,
            )
        pause = _operator_pause_record(loop_state)
        if pause and pause.get("requested") and loop_state.get("pending_decision"):
            loop_state["state"] = LOOP_PAUSE_REQUESTED
            save_loop_state(state_dir, loop_state)
            return {
                "state": LOOP_PAUSE_REQUESTED,
                "pending_decision": loop_state["pending_decision"],
                "operator_pause": pause,
            }
        if pause and pause.get("requested") and not loop_state.get("pending_decision"):
            _enter_paused(loop_state)
            save_loop_state(state_dir, loop_state)
            return {"state": LOOP_PAUSED, "operator_pause": loop_state.get("operator_pause")}
        loop_state["state"] = LOOP_WAITING_PRODUCT_DECISION if loop_state.get("pending_decision") else LOOP_ACTIVE_RUN
        save_loop_state(state_dir, loop_state)
        if loop_state.get("pending_decision") and _pending_needs_send(loop_state["pending_decision"]):
            # Do not auto-send while pause is requested.
            if not (pause and pause.get("requested")):
                prompt = _read_json(_state_ref(state_dir, loop_state["pending_decision"]["prompt_path"]))
                _attempt_pending_decision_send(state_dir, loop_state, prompt, sender=sender)
        result = {"state": loop_state["state"]}
        if loop_state.get("pending_decision"):
            result["pending_decision"] = loop_state["pending_decision"]
        return result
    if loop_state.get("pending_decision"):
        try:
            reconciled = _reconcile_completed_pending_run(state_dir, evidence_root, loop_state, loop_state["pending_decision"])
        except ContinuousLoopError as exc:
            loop_state["state"] = LOOP_BLOCKED
            loop_state["block_reason"] = str(exc)
            save_loop_state(state_dir, loop_state)
            return {"state": LOOP_BLOCKED, "block_reason": str(exc)}
        if reconciled:
            latest_path, latest_run, m9_context = reconciled
            pause = _operator_pause_record(loop_state)
            if pause and pause.get("requested"):
                _enter_paused(loop_state)
                save_loop_state(state_dir, loop_state)
                return {"state": LOOP_PAUSED, "operator_pause": loop_state.get("operator_pause")}
            if loop_state.get("candidate_attempts", 0) >= max_candidate_attempts:
                loop_state["state"] = LOOP_COOLDOWN
                loop_state["cooldown_reason"] = "max candidate attempts reached"
                save_loop_state(state_dir, loop_state)
                return {"state": LOOP_COOLDOWN}
            try:
                return _prepare_next_run(
                    state_dir,
                    latest_path,
                    latest_run,
                    loop_state,
                    m9_context,
                    sender=sender,
                    product_repository_path=product_repository_path,
                )
            except ContinuousLoopError as exc:
                loop_state["state"] = LOOP_BLOCKED
                loop_state["block_reason"] = str(exc)
                save_loop_state(state_dir, loop_state)
                return {"state": LOOP_BLOCKED, "block_reason": str(exc)}
        pause = _operator_pause_record(loop_state)
        if pause and pause.get("requested"):
            loop_state["state"] = LOOP_PAUSE_REQUESTED
            save_loop_state(state_dir, loop_state)
            return {
                "state": LOOP_PAUSE_REQUESTED,
                "pending_decision": loop_state["pending_decision"],
                "operator_pause": pause,
            }
        loop_state["state"] = LOOP_WAITING_PRODUCT_DECISION
        save_loop_state(state_dir, loop_state)
        pending = loop_state["pending_decision"]
        if _pending_needs_send(pending):
            prompt = _read_json(_state_ref(state_dir, pending["prompt_path"]))
            _attempt_pending_decision_send(state_dir, loop_state, prompt, sender=sender)
        return {"state": LOOP_WAITING_PRODUCT_DECISION, "pending_decision": loop_state["pending_decision"]}
    pause = _operator_pause_record(loop_state)
    if pause and pause.get("requested"):
        if loop_state.get("pending_decision"):
            loop_state["state"] = LOOP_PAUSE_REQUESTED
            save_loop_state(state_dir, loop_state)
            return {
                "state": LOOP_PAUSE_REQUESTED,
                "pending_decision": loop_state["pending_decision"],
                "operator_pause": pause,
            }
        _enter_paused(loop_state)
        save_loop_state(state_dir, loop_state)
        return {"state": LOOP_PAUSED, "operator_pause": loop_state.get("operator_pause")}
    latest = _latest_complete_run(state_dir, repository=BOOKSHELF_REPOSITORY)
    if not latest:
        cleared = _clear_stale_non_bookshelf_block(loop_state)
        loop_state["state"] = LOOP_IDLE
        if cleared:
            loop_state["block_reason"] = None
        save_loop_state(state_dir, loop_state)
        result = {"state": LOOP_IDLE}
        # Surface deferred non-BookShelf COMPLETE runs for the off-path watcher.
        deferred = _latest_complete_run(state_dir)
        if deferred and deferred[1].get("repository") != BOOKSHELF_REPOSITORY:
            result["deferred_repository"] = deferred[1].get("repository")
            result["deferred_run_id"] = deferred[1].get("run_id")
            result["deferred_reason"] = NON_BOOKSHELF_LOOP_DEFER_REASON
        return result
    latest_path, latest_run = latest
    try:
        m9_context = _load_m9_context(evidence_root, latest_run["repository"])
    except ContinuousLoopError as exc:
        if str(exc) == NON_BOOKSHELF_LOOP_DEFER_REASON:
            _clear_stale_non_bookshelf_block(loop_state)
            loop_state["state"] = LOOP_IDLE
            loop_state["block_reason"] = None
            save_loop_state(state_dir, loop_state)
            return {
                "state": LOOP_IDLE,
                "deferred_repository": latest_run.get("repository"),
                "deferred_run_id": latest_run.get("run_id"),
                "deferred_reason": NON_BOOKSHELF_LOOP_DEFER_REASON,
            }
        loop_state["state"] = LOOP_BLOCKED
        loop_state["block_reason"] = str(exc)
        save_loop_state(state_dir, loop_state)
        return {"state": LOOP_BLOCKED, "block_reason": str(exc)}
    loop_state["state"] = LOOP_PREPARING_NEXT_RUN
    _refresh_learning_context(loop_state, m9_context)
    if not _observation_recorded(loop_state, latest_run["run_id"]):
        loop_state["completed_run_observations"].append({"run_id": latest_run["run_id"], "path": str(latest_path), "observed_at": _now()})
    _record_selected_completed_consumption(state_dir, loop_state, latest_run)
    _begin_next_candidate_cycle(loop_state, latest_run)
    save_loop_state(state_dir, loop_state)
    if loop_state.get("candidate_attempts", 0) >= max_candidate_attempts:
        loop_state["state"] = LOOP_COOLDOWN
        loop_state["cooldown_reason"] = "max candidate attempts reached"
        save_loop_state(state_dir, loop_state)
        return {"state": LOOP_COOLDOWN}
    try:
        return _prepare_next_run(
            state_dir,
            latest_path,
            latest_run,
            loop_state,
            m9_context,
            sender=sender,
            product_repository_path=product_repository_path,
        )
    except ContinuousLoopError as exc:
        loop_state["state"] = LOOP_BLOCKED
        loop_state["block_reason"] = str(exc)
        save_loop_state(state_dir, loop_state)
        return {"state": LOOP_BLOCKED, "block_reason": str(exc)}


def main(argv=None):
    import argparse
    import json as _json

    parser = argparse.ArgumentParser(description="Production V1 continuous loop operator controls.")
    sub = parser.add_subparsers(dest="command", required=True)

    pause = sub.add_parser("pause", help="Request durable operator pause / maintenance window")
    pause.add_argument("--state-dir")
    pause.add_argument("--reason", required=True)
    pause.add_argument("--paused-by", default="operator", help="Authority id recorded in paused_by")

    resume = sub.add_parser("resume", help="Resume from PAUSED using resume_token")
    resume.add_argument("--state-dir")
    resume.add_argument("--resume-token", required=True)

    status = sub.add_parser("status", help="Print continuous-loop state including operator_pause")
    status.add_argument("--state-dir")

    args = parser.parse_args(argv)
    state_dir = prepare_runtime_state(args.state_dir)
    if args.command == "pause":
        result = request_operator_pause(
            state_dir,
            reason=args.reason,
            paused_by={"kind": "operator", "id": args.paused_by},
        )
    elif args.command == "resume":
        result = resume_operator_pause(state_dir, resume_token=args.resume_token)
    else:
        result = load_loop_state(state_dir)
    print(_json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
