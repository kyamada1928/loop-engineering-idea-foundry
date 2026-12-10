import hashlib
import json
import os
import re
from pathlib import Path

from scripts.existing_product_evolution import _normalize_priority_signal, _validate_proposal
from scripts.runtime_state import atomic_write_text


REPLENISHED_CATALOG_FILE = "production-v1-replenished-source-opportunities.json"
BASELINE_SOURCE_IDS = ("EVO-001", "EVO-002", "EVO-003", "EVO-004", "EVO-005", "EVO-006")
BOOKSHELF_IDENTITY = "となりの本棚"
DEFAULT_TARGET_USER = "unknown: target users are not explicitly identified in repository evidence"
EVIDENCE_FILES = ("README.md", "implementation_summary.md")

_SECTION_SPECS = (
    ("README.md", "## 未実装", "README.md#未実装", "unimplemented"),
    ("README.md", "## 今後の拡張予定", "README.md#今後の拡張予定", "planned"),
    ("implementation_summary.md", "## 残課題", "implementation_summary.md#残課題", "remaining"),
)

_BASELINE_PATTERNS = (
    (re.compile(r"編集|edit(?:ing)? screen", re.I), "EVO-001"),
    (re.compile(r"openbd|isbn補完|書誌データ補完", re.I), "EVO-002"),
    (re.compile(r"random_key|ランダム本棚取得|client-side shuffle|mvp.*shuffle", re.I), "EVO-003"),
    (re.compile(r"通報レビュー|admin report|report review", re.I), "EVO-004"),
    (re.compile(r"5冊|5-book|five-book|プラン別上限", re.I), "EVO-005"),
    (re.compile(r"sign in with apple|apple完全対応|インターフェース準備のみ", re.I), "EVO-006"),
)


def _atomic_json(path, payload):
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _read_text(path):
    path = Path(path)
    if not path.exists() or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def _looks_like_bookshelf(repository_path):
    root = Path(repository_path) if repository_path else None
    if not root or not root.is_dir():
        return False
    return BOOKSHELF_IDENTITY in _read_text(root / "README.md")


def resolve_bookshelf_product_repository(explicit=None):
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("IDEA_FOUNDRY_BOOKSHELF_PATH", "").strip()
    if env:
        candidates.append(Path(env))
    for path in candidates:
        if _looks_like_bookshelf(path):
            return path
    return None


def default_bookshelf_product_repository():
    env = os.environ.get("IDEA_FOUNDRY_BOOKSHELF_PATH", "").strip()
    sibling = Path(__file__).resolve().parents[1].parent / "BookShelf"
    return resolve_bookshelf_product_repository(env or sibling)


def _section_bullets(markdown, heading):
    idx = markdown.find(heading)
    if idx < 0:
        return []
    rest = markdown[idx + len(heading) :]
    nxt = re.search(r"\n## ", rest)
    body = rest[: nxt.start()] if nxt else rest
    bullets = []
    for line in body.splitlines():
        match = re.match(r"^\s*[-*]\s+(.+)$", line)
        if match:
            bullets.append(match.group(1).strip())
    return bullets


def _normalize_key(text):
    return re.sub(r"[^\w]+", "", (text or "").casefold(), flags=re.UNICODE)


def _baseline_source_id(text):
    blob = text or ""
    for pattern, source_id in _BASELINE_PATTERNS:
        if pattern.search(blob):
            return source_id
    return None


def _source_identity(section_slug, source_text):
    digest = hashlib.sha256(f"{section_slug}\n{source_text.strip()}".encode("utf-8")).hexdigest()[:16]
    return f"bookshelf:{section_slug}:{digest}"


def _evidence_fingerprint(evidence_ref, source_text):
    return hashlib.sha256(f"{evidence_ref}\n{source_text.strip()}".encode("utf-8")).hexdigest()


def repository_evidence_fingerprint(repository_path):
    parts = []
    root = Path(repository_path)
    for relative in EVIDENCE_FILES:
        payload = _read_text(root / relative).encode("utf-8")
        parts.append(f"{relative}:{hashlib.sha256(payload).hexdigest()}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _gap_copy(source_text, evidence_ref):
    text = source_text.strip()
    lowered = text.lower()
    if "課金" in text or "billing" in lowered:
        problem = "Paid plan / billing support is listed as unimplemented"
        return {
            "problem": problem,
            "rationale": "README lists billing as an explicit unimplemented product surface.",
            "proposed_change": "Define the smallest documented billing or plan-limit contract without inventing a payment provider.",
            "expected_user_value": "Operators can describe paid capability honestly instead of leaving an unimplemented commercial surface unnamed.",
            "scope_estimate": "large",
            "risks": ["Billing policy, store review, and plan limits are not specified beyond the unimplemented list"],
            "dependencies": [evidence_ref],
            "priority_signal": {"score": 4, "reason": "explicit unimplemented item with unspecified commercial policy"},
        }
    if re.fullmatch(r"dm", text, re.I) or text == "DM":
        return {
            "problem": "Direct messages are listed as unimplemented",
            "rationale": "Repository evidence lists DM as an explicit unimplemented social surface.",
            "proposed_change": "Define the smallest messaging contract implied by the documented DM gap before building delivery infrastructure.",
            "expected_user_value": "Users can understand whether private communication is intended instead of encountering a listed-but-absent DM surface.",
            "scope_estimate": "large",
            "risks": ["Messaging policy, privacy, and moderation requirements are unspecified"],
            "dependencies": [evidence_ref],
            "priority_signal": {"score": 4, "reason": "explicit unimplemented item with unspecified social policy"},
        }
    if "フォロー" in text or "follow" in lowered:
        return {
            "problem": "Follow relationships are listed as unimplemented",
            "rationale": "Repository evidence lists follow as an explicit unimplemented social surface.",
            "proposed_change": "Define the smallest follow-graph contract implied by the documented gap.",
            "expected_user_value": "Users can understand whether following other shelves or people is intended.",
            "scope_estimate": "medium",
            "risks": ["Social graph scope and privacy policy are unspecified"],
            "dependencies": [evidence_ref],
            "priority_signal": {"score": 4, "reason": "explicit unimplemented item with unspecified social graph scope"},
        }
    if "コメント" in text or "comment" in lowered:
        return {
            "problem": "Comment threads are listed as unimplemented",
            "rationale": "Repository evidence lists a comment field as an explicit unimplemented surface.",
            "proposed_change": "Define the smallest comment contract implied by the documented gap.",
            "expected_user_value": "Users can understand whether shelf discussion is intended.",
            "scope_estimate": "medium",
            "risks": ["Moderation and abuse-reporting policy for comments are unspecified"],
            "dependencies": [evidence_ref],
            "priority_signal": {"score": 4, "reason": "explicit unimplemented item with unspecified moderation policy"},
        }
    if "ランキング" in text or "ranking" in lowered:
        return {
            "problem": "Rankings are listed as unimplemented while MVP evidence centers random discovery",
            "rationale": "README lists rankings as unimplemented, while product constraints still center chance over ranking.",
            "proposed_change": "Record the ranking gap as source-backed future work and define whether it should remain out of MVP scope.",
            "expected_user_value": "Product intent about ranking versus random discovery stays explicit.",
            "scope_estimate": "large",
            "risks": ["Ranking would conflict with the documented random-discovery MVP center"],
            "dependencies": [evidence_ref],
            "priority_signal": {"score": 3, "reason": "explicit unimplemented item that conflicts with documented MVP constraints"},
        }
    if "レコメンド" in text or "recommend" in lowered:
        return {
            "problem": "Advanced recommendations are listed as unimplemented",
            "rationale": "Repository evidence lists advanced recommendations as future work beyond current random discovery.",
            "proposed_change": "Define whether recommendation work remains out of scope or needs a bounded evidence-backed next step.",
            "expected_user_value": "Discovery intent stays explicit instead of implying an unimplemented recommender.",
            "scope_estimate": "large",
            "risks": ["Recommendation quality and data requirements are unspecified"],
            "dependencies": [evidence_ref],
            "priority_signal": {"score": 3, "reason": "explicit unimplemented item with unspecified recommendation scope"},
        }
    if "バーコード" in text or "barcode" in lowered:
        return {
            "problem": "Barcode scanning is listed as unimplemented",
            "rationale": "README lists barcode reading as an explicit unimplemented capture path.",
            "proposed_change": "Define the smallest barcode-to-book-entry contract implied by the documented gap.",
            "expected_user_value": "Users can add books from physical copies without relying only on search or manual entry.",
            "scope_estimate": "medium",
            "risks": ["Camera permissions and ISBN lookup quality need validation"],
            "dependencies": [evidence_ref, "BookSearchService"],
            "priority_signal": {"score": 5, "reason": "explicit unimplemented capture path with a contained device boundary"},
        }
    if "ユーザー画像" in text or "image upload" in lowered:
        return {
            "problem": "User image upload is listed as unimplemented",
            "rationale": "README lists user image upload as an explicit unimplemented media surface.",
            "proposed_change": "Define the smallest image-upload contract implied by the documented gap.",
            "expected_user_value": "Users can understand whether custom images are intended on shelves or profiles.",
            "scope_estimate": "medium",
            "risks": ["Storage, moderation, and privacy requirements are unspecified"],
            "dependencies": [evidence_ref],
            "priority_signal": {"score": 4, "reason": "explicit unimplemented item with unspecified media policy"},
        }
    if "重複候補" in text or "自動マージ" in text or "候補比較" in text:
        return {
            "problem": "Book search duplicate-candidate presentation and auto-merge are unimplemented",
            "rationale": "implementation_summary lists advanced duplicate-candidate presentation and auto-merge as remaining work.",
            "proposed_change": "Define the smallest duplicate-candidate comparison path for book search without expanding into unrelated metadata providers.",
            "expected_user_value": "Users can choose among likely duplicate book records instead of creating near-copies.",
            "scope_estimate": "medium",
            "risks": ["Duplicate matching quality and merge rules are not fully specified"],
            "dependencies": [evidence_ref, "BookSearchService"],
            "priority_signal": {"score": 6, "reason": "explicit remaining search-quality gap on an existing service boundary"},
        }
    return {
        "problem": f"Documented product gap remains unimplemented: {text}",
        "rationale": f"Repository evidence lists this item under {evidence_ref}.",
        "proposed_change": "Define the smallest evidence-backed improvement implied by this documented gap.",
        "expected_user_value": "The documented gap becomes an explicit, reviewable product opportunity instead of remaining an untracked README item.",
        "scope_estimate": "medium",
        "risks": ["Scope beyond the documented bullet is unspecified"],
        "dependencies": [evidence_ref],
        "priority_signal": {"score": 5, "reason": "explicit documented gap outside the exhausted baseline catalog"},
    }


def collect_explicit_gap_records(repository_path):
    root = Path(repository_path)
    records = []
    seen_keys = set()
    for relative, heading, evidence_ref, section_slug in _SECTION_SPECS:
        for source_text in _section_bullets(_read_text(root / relative), heading):
            baseline = _baseline_source_id(source_text)
            if baseline:
                continue
            key = _normalize_key(source_text)
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            records.append(
                {
                    "source_text": source_text,
                    "evidence": [evidence_ref],
                    "section_slug": section_slug,
                    "source_identity": _source_identity(section_slug, source_text),
                    "evidence_fingerprint": _evidence_fingerprint(evidence_ref, source_text),
                }
            )
    return records


def _empty_catalog():
    return {
        "schema_version": 1,
        "product_id": "bookshelf",
        "repository": "kyamada1928/BookShelf",
        "read_only": True,
        "baseline_source_ids": list(BASELINE_SOURCE_IDS),
        "evidence_fingerprint": None,
        "assignments": {},
        "max_source_number": len(BASELINE_SOURCE_IDS),
        "opportunities": [],
    }


def load_replenished_catalog(catalog_path):
    path = Path(catalog_path)
    if not path.exists():
        return _empty_catalog()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        return _empty_catalog()
    payload.setdefault("opportunities", [])
    return payload


def persist_replenished_catalog(catalog_path, catalog):
    path = Path(catalog_path)
    serialized = json.dumps(catalog, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == serialized:
        return catalog
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(serialized, encoding="utf-8")
    os.replace(tmp, path)
    return catalog


def _next_proposal_id(existing_ids):
    numbers = {int(item.split("-")[1]) for item in existing_ids if re.fullmatch(r"EVO-\d{3}", item or "")}
    numbers.update(int(item.split("-")[1]) for item in BASELINE_SOURCE_IDS)
    return f"EVO-{max(numbers) + 1:03d}"


def _build_opportunity(record, proposal_id, target_user):
    copy = _gap_copy(record["source_text"], record["evidence"][0])
    item = {
        "proposal_id": proposal_id,
        "source_identity": record["source_identity"],
        "source_text": record["source_text"],
        "problem": copy["problem"],
        "target_user": target_user,
        "rationale": copy["rationale"],
        "proposed_change": copy["proposed_change"],
        "expected_user_value": copy["expected_user_value"],
        "scope_estimate": copy["scope_estimate"],
        "risks": copy["risks"],
        "dependencies": copy["dependencies"],
        "source_context": list(record["evidence"]),
        "evidence": list(record["evidence"]),
        "evidence_fingerprint": record["evidence_fingerprint"],
        "priority_signal": copy["priority_signal"],
        "catalog_origin": "replenished",
    }
    return item


def replenish_source_opportunities(*, repository_path=None, catalog_path, exclusions=None, target_user=None):
    catalog_path = Path(catalog_path)
    exclusions = {item for item in (exclusions or []) if isinstance(item, str) and item}
    target_user = target_user or DEFAULT_TARGET_USER
    existing = load_replenished_catalog(catalog_path)
    if not _looks_like_bookshelf(repository_path):
        return {"status": "no_evidence", "opportunities": [], "catalog": existing}
    records = collect_explicit_gap_records(repository_path)
    by_identity = {item.get("source_identity"): item for item in existing.get("opportunities") or [] if item.get("source_identity")}
    assignments = dict(existing.get("assignments") or {})
    for item in existing.get("opportunities") or []:
        if item.get("source_identity") and item.get("proposal_id"):
            assignments[item["source_identity"]] = item["proposal_id"]
    used_ids = set(BASELINE_SOURCE_IDS)
    used_ids.update(assignments.values())
    used_ids.update(item for item in exclusions if re.fullmatch(r"EVO-\d{3}", item))
    max_source_number = int(existing.get("max_source_number") or len(BASELINE_SOURCE_IDS))
    numbered = [int(item.split("-")[1]) for item in used_ids if re.fullmatch(r"EVO-\d{3}", item)]
    if numbered:
        max_source_number = max(max_source_number, max(numbered))
    opportunities = []
    for record in records:
        identity = record["source_identity"]
        proposal_id = assignments.get(identity)
        if identity in exclusions or proposal_id in exclusions:
            continue
        if proposal_id is None:
            proposal_id = _next_proposal_id(used_ids | {f"EVO-{max_source_number:03d}"})
            used_ids.add(proposal_id)
            max_source_number = max(max_source_number, int(proposal_id.split("-")[1]))
            assignments[identity] = proposal_id
            current = _build_opportunity(record, proposal_id, target_user)
        else:
            current = by_identity.get(identity) or _build_opportunity(record, proposal_id, target_user)
        opportunities.append(current)
    catalog = _empty_catalog()
    catalog["evidence_fingerprint"] = repository_evidence_fingerprint(repository_path)
    catalog["assignments"] = assignments
    catalog["max_source_number"] = max_source_number
    catalog["opportunities"] = opportunities
    persist_replenished_catalog(catalog_path, catalog)
    status = "replenished" if opportunities else "no_new_opportunities"
    return {"status": status, "opportunities": opportunities, "catalog": catalog}


def source_proposals_from_catalog(catalog, *, exclusions=None):
    exclusions = {item for item in (exclusions or []) if isinstance(item, str) and item}
    proposals = []
    for item in catalog.get("opportunities") or []:
        aliases = {item.get("proposal_id"), item.get("source_identity")}
        aliases.discard(None)
        if aliases & exclusions:
            continue
        proposal = {
            "proposal_id": item["proposal_id"],
            "title": f"Improve BookShelf: {item['problem'][:72]}",
            "problem_opportunity": item["problem"],
            "target_user": item["target_user"],
            "rationale": item["rationale"],
            "proposed_change": item["proposed_change"],
            "expected_user_value": item["expected_user_value"],
            "scope_estimate": item["scope_estimate"],
            "risks": item["risks"],
            "dependencies": item["dependencies"],
            "evidence": item["evidence"],
            "priority_signal": _normalize_priority_signal(item["priority_signal"]),
            "source_identity": item["source_identity"],
            "source_text": item.get("source_text"),
            "evidence_fingerprint": item.get("evidence_fingerprint"),
            "catalog_origin": "replenished",
        }
        _validate_proposal(proposal)
        proposals.append(proposal)
    return proposals
