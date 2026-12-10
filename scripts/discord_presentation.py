"""ja-JP presentation of idea-foundry Human Decision cards on Discord.

Display only.  The canonical prompt text, callback values, decision ids, ledger and the
Telegram rendering are unchanged; this module rewrites the human-facing text and button
labels just before a Discord send.  Any rendering failure returns the canonical English
card unchanged.  The label set mirrors koki-agent-kit
``scripts/human-decision-transport/discord-presenter.mjs``.
"""

import copy
import re

DEFAULT_DISCORD_LOCALE = "ja-JP"
ENGLISH_FALLBACK_LOCALE = "en"

DISCORD_TRUNCATION_MARK_JA = "\n…（長いため省略しました。全文は idea-foundry の判断 artifact にあります）"

_M8_RE = re.compile(r"^m8:v1:(approve|reject|defer):([A-Za-z0-9_.-]{1,80})(?::.*)?$")
_PV1_PRODUCT_RE = re.compile(r"^pv1:product:(approve|reject|defer):([A-Za-z0-9_.-]{1,80})(?::.*)?$")
_PV1_ISSUE_RE = re.compile(r"^pv1:issue:(ready|reject|duplicate|defer):([A-Za-z0-9_.-]{1,80})$")

ACTION_LABELS_JA = {
    "approve": "✅ 承認",
    "reject": "❌ 却下",
    "defer": "⏸ 保留",
}

KIND_ACTION_LABELS_JA = {
    "issue-ready": {
        "ready": "✅ Issue作成を承認",
        "reject": "❌ 却下",
        "duplicate": "♻️ 重複として記録",
        "defer": "⏸ 保留",
    },
    "recovery": {
        "approve": "✅ 復旧を承認",
        "reject": "❌ 中止",
    },
    "completion-feedback": {
        "approve": "✅ 次へ進む",
        "reject": "❌ 却下",
        "defer": "⏸ 保留",
    },
}

KIND_TITLES_JA = {
    "product-decision": "🎯 プロダクト方針の確認",
    "completion-feedback": "🔄 次の改善候補の確認",
    "recovery": "♻️ 復旧の確認",
    "issue-ready": "📋 Issue作成の確認",
}
_TITLE_PREFIXES = ("📋", "🔁 Issue", "🎯")

# Discord message limit; mirrors human_decision_transport.DISCORD_MESSAGE_LIMIT.
DISCORD_TEXT_LIMIT = 2000
FACTS_TRUNCATED_JA = "…（提案の詳細は長いため一部省略しました。全文は idea-foundry の判断 artifact にあります）"

DECISION_TYPE_LABELS_JA = {
    "new_product_candidate_selection": "新規プロダクト候補の選択",
    "existing_product_improvement_selection": "既存プロダクト改善の選択",
    "handoff_confirmation": "handoff の確認",
    "repository_creation_approval": "リポジトリ作成の承認",
    "initial_issue_approval": "初回実装 Issue の承認",
    "continuous_loop_recovery": "Loop 復旧",
}

ISSUE_READY_CONSEQUENCE_JA = [
    "この判断のあと:",
    "- ✅ Issue作成を承認: GitHub Issue を作成し、agent:ready を付けて実装準備へ進みます。",
    "- ❌ 却下: Issue は作成しません。",
    "- ♻️ 重複として記録: 重複として記録し、Issue は作成しません。",
    "- ⏸ 保留: 今は Issue を作成せず、判断を保留します。",
]

# Exact canonical English sentences of the idea-foundry templates.  Anything not listed here is
# shown verbatim so that meaning, risks, acceptance criteria and out-of-scope are never altered.
SENTENCES_JA = {
    "Production V1 — Issue Review": "📋 Issue作成の確認（Production V1）",
    "Replacement Issue Review — same run, same gate. Previous message was sent on a non-authoritative transport.": (
        "🔁 Issue作成の確認（再送）— 同じ Run・同じゲートです。前回のメッセージは判断権限のない経路で送信されました。"
    ),
    "Replacement Issue Review — same run, same gate. Previous card's buttons expired.": (
        "🔁 Issue作成の確認（再送）— 同じ Run・同じゲートです。前回のカードのボタンが期限切れになりました。"
    ),
    "Replacement Issue Review — same run, same gate. Previous message had no usable buttons.": (
        "🔁 Issue作成の確認（再送）— 同じ Run・同じゲートです。前回のメッセージには使えるボタンがありませんでした。"
    ),
    "Fresh Issue Ready for a new slice. The previous Issue Ready decision was deferred for a different scope and is not approval.": (
        "新しいスライスの Issue作成の確認です。前回の Issue Ready 判断は別の範囲で保留されたもので、承認ではありません。"
    ),
    "This product decision does not grant implementation write approval, add agent:ready, or override Fleet policy.": (
        "このプロダクト判断は、実装の書き込み承認・agent:ready の付与・Fleet ポリシーの上書きを行いません。"
    ),
    (
        "Consequence: approval records only a product handoff confirmation for audit. "
        "Rejection records that this handoff is not confirmed. Neither response creates repositories, "
        "creates GitHub Issues, adds agent:ready, mutates Fleet, or grants implementation write approval."
    ): (
        "この判断のあと: 承認は監査用にプロダクト handoff の確認だけを記録します。"
        "却下はこの handoff が未確認であることを記録します。"
        "どちらの回答も、リポジトリ作成・GitHub Issue 作成・agent:ready の付与・Fleet の変更・実装の書き込み承認を行いません。"
    ),
    "Initial implementation issue approval": "初回実装 Issue の承認",
    "APPROVE authorizes one live Issue from this draft fingerprint, then agent:ready.": (
        "承認すると、この draft fingerprint から GitHub Issue を1件作成することを許可し、その後 agent:ready を付けます。"
    ),
    "REJECT does not create an Issue, add agent:ready, start Codex, or change the consumer repository.": (
        "却下した場合、Issue 作成・agent:ready の付与・Codex の開始・利用側リポジトリの変更は行いません。"
    ),
    "This decision does not grant implementation write approval.": "この判断は実装の書き込み承認ではありません。",
    "Approve to continue toward Issue Ready for this next slice.": "承認すると、この次のスライスの Issue Ready へ進みます。",
    "Reject to skip this candidate without creating an Issue.": "却下すると、Issue を作成せずにこの候補をスキップします。",
    "- Keep UNVERIFIED_EXTERNAL_DEPENDENCY entries unverified": "- UNVERIFIED_EXTERNAL_DEPENDENCY は未検証のまま維持します",
    "- Prefer fixtures / closed-loop adapters": "- fixture / closed-loop adapter を優先します",
    "automatic recovery was not safe": "自動復旧は安全ではないため実行していません。",
    "[🔄 再照合] re-run recovery watcher once": "[✅ 復旧を承認] 復旧 watcher を1回だけ再実行します（再照合）。",
    "[⏹ 停止] keep loop stopped until operator intervention": "[❌ 中止] オペレーターが介入するまで Loop を停止したままにします。",
    "(unknown)": "不明（`unknown`）",
    "APPROVE selects this goal and continues toward Issue Ready.": "承認すると、このゴールを選択して Issue Ready へ進みます。",
    "REJECT skips this goal. No Issue is created.": "却下すると、このゴールをスキップします。Issue は作成しません。",
    "DEFER parks this goal. No Issue is created.": "保留すると、このゴールを保留します。Issue は作成しません。",
    "This decision does not create a GitHub Issue, add agent:ready, or start implementation.": (
        "この判断では GitHub Issue の作成・agent:ready の付与・実装の開始は行いません。"
    ),
    "This card starts with no choice.": "このカードは未選択の状態から始まります。",
    "unspecified": "未指定（`unspecified`）",
    "- unspecified": "- 未指定（`unspecified`）",
}

# `Label:` section headings (no value on the same line).
HEADINGS_JA = {
    "Proposal": "提案:",
    "Goal": "目標:",
    "Risk": "リスク:",
    "Scope": "今回実装する範囲:",
    "Issue title": "Issue:",
    "Acceptance Criteria": "受け入れ条件:",
    "Out of Scope": "今回やらないこと:",
    "Objective": "目的:",
    "Loop": "ループ:",
    "Last completed": "最後に完了したもの:",
    "Automation": "自動復旧:",
    "Identity candidates": "Repository 候補:",
    "Actions": "操作:",
    "Proposed next slice": "次のスライス案:",
    "Key acceptance criteria": "主な受け入れ条件:",
    "External dependency impact": "外部依存への影響:",
    "Initial implementation issue": "初回実装 Issue:",
    "External integrations": "外部連携:",
    "External dependencies": "外部依存:",
}

# `Label: value` lines.  Identifier values are shown in code formatting, prose verbatim.
_PROSE_FIELDS_JA = {
    "Product": "プロダクト",
    "Program": "プログラム",
    "Slice": "スライス",
    "Run": "Run",
    "Objective": "目的",
    "Repository": "Repository",
}
_ID_FIELDS_JA = {
    "Decision ID": "判断ID",
    "Target": "対象",
    "Work item": "作業項目",
    "Proposal": "提案ID",
}
# Template fields that only one card kind emits; elsewhere such a line is left verbatim.
_KIND_ID_FIELDS_JA = {
    "recovery": {"Stage": "停止段階", "Reason": "理由"},
    "completion-feedback": {"Merge SHA": "マージ SHA"},
    "product-decision": {"Candidate": "候補ID", "Draft fingerprint": "Draft fingerprint"},
}

_FIELD_RE = re.compile(r"^([A-Za-z][A-Za-z ]{0,30}):(?:\s(.*))?$")
_RESPOND_RE = re.compile(r"^Respond with ([A-Z]+) (.+) or ([A-Z]+) (.+)\.$")
_COMPLETED_RE = re.compile(r"^Completed: Issue #(\d+) / PR #(\d+) MERGED$")
_PR_MERGED_RE = re.compile(r"^PR #(\d+) MERGED$")
_PRODUCT_DECISION_TITLE_RE = re.compile(r"^Product Decision — (.+)$")
_DECISION_ID_LIKE_RE = re.compile(r"^DEC-[A-Za-z0-9_.-]+$")


class DiscordPresentationError(ValueError):
    pass


def parse_callback(value):
    """``{namespace, action, id, kind}`` for an idea-foundry callback value, else None."""
    if not isinstance(value, str):
        return None
    match = _PV1_ISSUE_RE.fullmatch(value)
    if match:
        return {"namespace": "pv1:issue", "action": match.group(1), "id": match.group(2), "kind": "issue-ready"}
    match = _PV1_PRODUCT_RE.fullmatch(value)
    if match:
        return {"namespace": "pv1:product", "action": match.group(1), "id": match.group(2), "kind": "product-decision"}
    match = _M8_RE.fullmatch(value)
    if match:
        decision_id = match.group(2)
        if decision_id.startswith("DEC-OPR-"):
            kind = "recovery"
        elif decision_id.startswith("DEC-CFB-"):
            kind = "completion-feedback"
        else:
            kind = "product-decision"
        return {"namespace": "m8:v1", "action": match.group(1), "id": decision_id, "kind": kind}
    return None


def _buttons(presentation):
    for block in (presentation or {}).get("blocks") or []:
        for button in (block or {}).get("buttons") or []:
            if isinstance(button, dict):
                yield button


def decision_kind(presentation):
    kinds = {parsed["kind"] for parsed in (parse_callback(button.get("value")) for button in _buttons(presentation)) if parsed}
    if len(kinds) != 1:
        raise DiscordPresentationError("presentation does not carry exactly one idea-foundry decision kind")
    return kinds.pop()


def action_label(action, *, kind):
    label = (KIND_ACTION_LABELS_JA.get(kind) or {}).get(action) or ACTION_LABELS_JA.get(action)
    if not label:
        raise DiscordPresentationError(f"no Japanese label for action {action!r}")
    return label


def relabel_presentation(presentation):
    """Copy of ``presentation`` with Japanese labels; values, styles and layout unchanged."""
    if presentation is None:
        return None
    localized = copy.deepcopy(presentation)
    for button in _buttons(localized):
        parsed = parse_callback(button.get("value"))
        if parsed:
            button["label"] = action_label(parsed["action"], kind=parsed["kind"])
    if [b.get("value") for b in _buttons(localized)] != [b.get("value") for b in _buttons(presentation)]:
        raise DiscordPresentationError("callback values changed while relabeling")
    return localized


def _code(value):
    value = str(value).strip()
    return f"`{value}`" if value and "`" not in value else value


def _translate_template_line(line):
    """Exact template lines only (safe inside free-text sections); None when not a template line."""
    if line in SENTENCES_JA:
        return SENTENCES_JA[line]
    match = _PR_MERGED_RE.fullmatch(line.strip())
    if match:
        return f"PR #{match.group(1)}（`MERGED`）"
    return None


def _translate_line(line, *, kind):
    template = _translate_template_line(line)
    if template is not None:
        return template
    stripped = line.strip()
    if not stripped:
        return line
    match = _PRODUCT_DECISION_TITLE_RE.fullmatch(stripped)
    if match:
        return f"{KIND_TITLES_JA['product-decision']} — {match.group(1)}"
    match = _COMPLETED_RE.fullmatch(stripped)
    if match:
        return f"完了: Issue #{match.group(1)} / PR #{match.group(2)}（`MERGED`）"
    match = _RESPOND_RE.fullmatch(stripped)
    if match:
        return (
            f"テキストでの回答形式: `{match.group(1)} {match.group(2)}` / `{match.group(3)} {match.group(4)}`"
            "（Discord ではボタンで回答します）"
        )
    match = _FIELD_RE.fullmatch(stripped)
    if not match:
        return line
    label, value = match.group(1), (match.group(2) or "").strip()
    if not value:
        return HEADINGS_JA.get(label, line)
    if label == "Decision":
        if value in DECISION_TYPE_LABELS_JA:
            return f"判断種別: {DECISION_TYPE_LABELS_JA[value]}（`{value}`）"
        if _DECISION_ID_LIKE_RE.fullmatch(value):
            return f"判断ID: `{value}`"
        return line
    id_fields = {**_ID_FIELDS_JA, **_KIND_ID_FIELDS_JA.get(kind, {})}
    if label in id_fields:
        return f"{id_fields[label]}: {_code(value)}"
    if label in _PROSE_FIELDS_JA:
        return f"{_PROSE_FIELDS_JA[label]}: {value}"
    return line


def _translate_lines(source, *, kind):
    """Translate template lines; the body under a heading-only line stays verbatim up to the next blank line."""
    lines = []
    in_free_text = False
    for line in source:
        if not line.strip():
            in_free_text = False
            lines.append(line)
            continue
        if in_free_text:
            template = _translate_template_line(line)
            lines.append(line if template is None else template)
            continue
        match = _FIELD_RE.fullmatch(line.strip())
        if match and not match.group(2) and match.group(1) in HEADINGS_JA:
            in_free_text = True
            lines.append(HEADINGS_JA[match.group(1)])
            continue
        lines.append(_translate_line(line, kind=kind))
    return lines


def _proposal_view(context):
    """Japanese facts from the trusted decision context, for prompts that do not show them."""
    proposal = context.get("proposal") if isinstance(context.get("proposal"), dict) else None
    if not proposal:
        return []
    product = context.get("product") if isinstance(context.get("product"), dict) else {}
    repository = context.get("repository") if isinstance(context.get("repository"), dict) else {}

    def items(key):
        return [item.strip() for item in (proposal.get(key) or []) if isinstance(item, str) and item.strip()]

    lines = []
    if product.get("name") or product.get("product_id"):
        name = product.get("name") or product.get("product_id")
        suffix = f"（`{product['product_id']}`）" if product.get("name") and product.get("product_id") else ""
        lines.append(f"プロダクト: {name}{suffix}")
    if repository.get("full_name"):
        lines.append(f"Repository: {repository['full_name']}")
    if proposal.get("proposal_id"):
        lines.append(f"提案ID: `{proposal['proposal_id']}`")
    sections = [
        ("提案:", proposal.get("title")),
        ("目的:", proposal.get("objective") or proposal.get("proposed_change")),
        ("今回実装する範囲:", proposal.get("scope_estimate")),
        ("期待される価値:", proposal.get("expected_user_value")),
    ]
    for heading, value in sections:
        if isinstance(value, str) and value.strip():
            lines.extend(["", heading, value.strip()])
    for heading, key in (
        ("リスク:", "risks"),
        ("受け入れ条件:", "acceptance_criteria"),
        ("今回やらないこと:", "out_of_scope"),
        ("依存関係:", "dependencies"),
    ):
        values = items(key)
        if values:
            lines.extend(["", heading, *[f"- {item}" for item in values]])
    return lines


def _join(lines):
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def localize_decision_text(text, *, kind, context=None, limit=DISCORD_TEXT_LIMIT):
    lines = _translate_lines((text or "").split("\n"), kind=kind)
    if not any(line.startswith(_TITLE_PREFIXES) for line in lines):
        lines = [KIND_TITLES_JA[kind], "", *lines]
    if kind == "issue-ready":
        lines.extend(["", *ISSUE_READY_CONSEQUENCE_JA])
    facts = _proposal_view(context) if isinstance(context, dict) and not context.get("approval_summary") else []
    if not facts:
        return _join(lines)
    head, rest = lines[0], lines[1:]
    # Facts only get the room the canonical text leaves, so identity and safety lines are never truncated.
    budget = limit - len(_join([head, "", "", *rest])) - 2
    shown = list(facts)
    if len("\n".join(shown)) > budget:
        while shown and len("\n".join([*shown, FACTS_TRUNCATED_JA])) > budget:
            shown.pop()
        shown = [*shown, FACTS_TRUNCATED_JA] if shown else []
    if not shown:
        return _join(lines)
    return _join([head, "", *shown, "", *rest])


def present_discord_decision(prompt, presentation, *, context=None, locale=DEFAULT_DISCORD_LOCALE, on_fallback=None):
    """Return ``(text, presentation, locale)`` for a Discord send; English canonical on any failure."""
    if locale == ENGLISH_FALLBACK_LOCALE:
        return prompt, presentation, ENGLISH_FALLBACK_LOCALE
    try:
        kind = decision_kind(presentation)
        localized_presentation = relabel_presentation(presentation)
        text = localize_decision_text(prompt, kind=kind, context=context)
        return text, localized_presentation, DEFAULT_DISCORD_LOCALE
    except Exception as exc:  # noqa: BLE001 - presentation must never block the canonical card
        if on_fallback is not None:
            on_fallback(exc)
        return prompt, presentation, ENGLISH_FALLBACK_LOCALE
