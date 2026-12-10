import copy
import json

import pytest

import scripts.discord_presentation as discord_presentation
from scripts.completion_feedback_bridge import build_decision_context
from scripts.discord_presentation import (
    DISCORD_TRUNCATION_MARK_JA,
    action_label,
    parse_callback,
    present_discord_decision,
    relabel_presentation,
)
from scripts.human_decision_transport import DISCORD_MESSAGE_LIMIT, decision_fingerprint
from scripts.m8_telegram_live_trial import build_m8_button_presentation, live_trial_prompt, send_prompt_via_openclaw
from scripts.production_v1_offpath_recovery import build_recovery_button_presentation, build_recovery_decision_context
from tests.test_human_decision_transport_neutrality import (
    IF_CHANNEL,
    RecordingRunner,
    _registry,
    _set_authority,
    openclaw_discord_send_stdout,
)

RUN_ID = "human-goal-IDEA-2026-002-habit-ops-v1"


def _issue_ready_presentation(run_id=RUN_ID):
    return {
        "blocks": [
            {"type": "buttons", "buttons": [{"label": "Create Issue + Ready", "value": f"pv1:issue:ready:{run_id}", "style": "success"}]},
            {"type": "buttons", "buttons": [{"label": "Reject", "value": f"pv1:issue:reject:{run_id}", "style": "danger"}]},
            {"type": "buttons", "buttons": [{"label": "Duplicate", "value": f"pv1:issue:duplicate:{run_id}", "style": "secondary"}]},
            {"type": "buttons", "buttons": [{"label": "Defer", "value": f"pv1:issue:defer:{run_id}", "style": "secondary"}]},
        ]
    }


def _slice_issue_ready_text(prefix=None):
    lines = [
        "Production V1 — Issue Review",
        "",
        "Product: Example Habit Tracker",
        "Program: HABIT-OPS-V1",
        "Slice: S1",
        f"Run: {RUN_ID}",
        "",
        "Issue title:",
        "HABIT Operations Loop V1 S1: Observe",
        "",
        "Scope:",
        "Implement only the Observe foundation.",
        "",
        "Acceptance Criteria:",
        "- every observed candidate receives exactly one canonical candidate id",
        "",
        "Out of Scope:",
        "- S6 Publish",
        "- unspecified",
    ]
    text = "\n".join(lines)
    return f"{prefix}\n\n{text}" if prefix else text


def _product_context(**overrides):
    context = {
        "decision_id": "DEC-PV1-007-PRODUCT-001",
        "decision_type": "existing_product_improvement_selection",
        "run_id": "production-v1-run-007",
        "source_run": "production-v1-run-007",
        "work_item_id": "PV1-007-BOOKSHELF-EVO-011",
        "trial_id": "production-v1-run-007",
        "observed_at": "2026-10-01T00:00:00Z",
        "product": {"product_id": "BOOKSHELF", "name": "BookShelf"},
        "repository": {"full_name": "kyamada1928/BookShelf"},
        "proposal": {
            "proposal_id": "PV1-EVO-011",
            "title": "Add reading streaks",
            "objective": "Show consecutive reading days on the shelf page.",
            "scope_estimate": "small",
            "expected_user_value": "Readers keep a daily habit.",
            "risks": ["Streak resets could discourage readers."],
            "acceptance_criteria": ["Streak counts consecutive days.", "Missing a day resets the streak."],
            "out_of_scope": ["Push notifications"],
            "dependencies": ["UNVERIFIED_EXTERNAL_DEPENDENCY: none"],
        },
        "target": {"track": "existing-product", "product_id": "BOOKSHELF", "proposal_id": "PV1-EVO-011", "repository": "kyamada1928/BookShelf"},
    }
    context.update(overrides)
    return context


def _labels(presentation):
    return [button["label"] for block in presentation["blocks"] for button in block["buttons"]]


def _values_and_styles(presentation):
    return [(button["value"], button.get("style")) for block in presentation["blocks"] for button in block["buttons"]]


def test_callback_kind_is_derived_from_the_canonical_value():
    assert parse_callback(f"pv1:issue:ready:{RUN_ID}")["kind"] == "issue-ready"
    assert parse_callback("pv1:product:approve:DEC-1")["kind"] == "product-decision"
    assert parse_callback("m8:v1:approve:DEC-PV1-007-PRODUCT-001")["kind"] == "product-decision"
    assert parse_callback("m8:v1:reject:DEC-OPR-abc")["kind"] == "recovery"
    assert parse_callback("m8:v1:defer:DEC-CFB-x")["kind"] == "completion-feedback"
    assert parse_callback("ak:v1:approve:x") is None
    assert parse_callback(None) is None


def test_button_labels_follow_the_shared_label_set():
    assert action_label("approve", kind="product-decision") == "✅ 承認"
    assert action_label("reject", kind="product-decision") == "❌ 却下"
    assert action_label("defer", kind="product-decision") == "⏸ 保留"
    assert action_label("ready", kind="issue-ready") == "✅ Issue作成を承認"
    assert action_label("duplicate", kind="issue-ready") == "♻️ 重複として記録"
    assert action_label("approve", kind="recovery") == "✅ 復旧を承認"
    assert action_label("reject", kind="recovery") == "❌ 中止"
    assert action_label("approve", kind="completion-feedback") == "✅ 次へ進む"
    with pytest.raises(ValueError):
        action_label("merge", kind="product-decision")


def test_relabel_keeps_values_styles_and_layout_and_does_not_mutate_the_input():
    presentation = _issue_ready_presentation()
    original = copy.deepcopy(presentation)
    localized = relabel_presentation(presentation)
    assert presentation == original
    assert _labels(localized) == ["✅ Issue作成を承認", "❌ 却下", "♻️ 重複として記録", "⏸ 保留"]
    assert _values_and_styles(localized) == _values_and_styles(original)
    assert len(localized["blocks"]) == len(original["blocks"])
    assert decision_fingerprint(localized) == decision_fingerprint(original)


@pytest.mark.parametrize(
    "prefix, expected_prefix",
    [
        (None, None),
        (
            "Replacement Issue Review — same run, same gate. Previous card's buttons expired.",
            "🔁 Issue作成の確認（再送）— 同じ Run・同じゲートです。前回のカードのボタンが期限切れになりました。",
        ),
        (
            "Replacement Issue Review — same run, same gate. Previous message was sent on a non-authoritative transport.",
            "🔁 Issue作成の確認（再送）— 同じ Run・同じゲートです。前回のメッセージは判断権限のない経路で送信されました。",
        ),
        (
            "Fresh Issue Ready for a new slice. The previous Issue Ready decision was deferred for a different scope and is not approval.",
            "新しいスライスの Issue作成の確認です。前回の Issue Ready 判断は別の範囲で保留されたもので、承認ではありません。",
        ),
    ],
)
def test_issue_ready_card_is_japanese_with_canonical_values(prefix, expected_prefix):
    text, presentation, locale = present_discord_decision(_slice_issue_ready_text(prefix), _issue_ready_presentation())
    assert locale == "ja-JP"
    lines = text.split("\n")
    if expected_prefix:
        assert lines[0] == expected_prefix
    assert "📋 Issue作成の確認（Production V1）" in lines
    assert "プロダクト: Example Habit Tracker" in lines
    assert "プログラム: HABIT-OPS-V1" in lines
    assert "スライス: S1" in lines
    assert f"Run: {RUN_ID}" in lines
    assert "Issue:" in lines and "HABIT Operations Loop V1 S1: Observe" in lines
    assert "受け入れ条件:" in lines
    assert "- every observed candidate receives exactly one canonical candidate id" in lines
    assert "今回やらないこと:" in lines and "- S6 Publish" in lines
    assert "- 未指定（`unspecified`）" in lines
    assert lines[-5:] == [
        "この判断のあと:",
        "- ✅ Issue作成を承認: GitHub Issue を作成し、agent:ready を付けて実装準備へ進みます。",
        "- ❌ 却下: Issue は作成しません。",
        "- ♻️ 重複として記録: 重複として記録し、Issue は作成しません。",
        "- ⏸ 保留: 今は Issue を作成せず、判断を保留します。",
    ]
    assert "Production V1 — Issue Review" not in text
    assert _labels(presentation) == ["✅ Issue作成を承認", "❌ 却下", "♻️ 重複として記録", "⏸ 保留"]


def test_legacy_issue_ready_template_headings_are_japanese():
    text = "\n".join(
        ["Production V1 — Issue Review", "", "Product: BookShelf", "Run: #006", "", "Proposal:", "Reading streaks", "", "Goal:", "Keep habit", "", "Risk:", "unspecified", "", "Scope:", "small"]
    )
    rendered, _presentation, _locale = present_discord_decision(text, _issue_ready_presentation("production-v1-run-006"))
    lines = rendered.split("\n")
    for expected in ["提案:", "Reading streaks", "目標:", "Keep habit", "リスク:", "未指定（`unspecified`）", "今回実装する範囲:", "small", "Run: #006"]:
        assert expected in lines


def test_product_decision_card_shows_proposal_facts_from_the_trusted_context():
    context = _product_context()
    text, presentation, locale = present_discord_decision(
        live_trial_prompt(context), build_m8_button_presentation(context), context=context
    )
    assert locale == "ja-JP"
    lines = text.split("\n")
    assert lines[0] == "🎯 プロダクト方針の確認"
    order = [
        "プロダクト: BookShelf（`BOOKSHELF`）",
        "Repository: kyamada1928/BookShelf",
        "提案ID: `PV1-EVO-011`",
        "提案:",
        "目的:",
        "今回実装する範囲:",
        "期待される価値:",
        "リスク:",
        "受け入れ条件:",
        "今回やらないこと:",
        "依存関係:",
        "判断種別: 既存プロダクト改善の選択（`existing_product_improvement_selection`）",
        "判断ID: `DEC-PV1-007-PRODUCT-001`",
        "対象: `PV1-EVO-011`",
    ]
    assert [lines.index(item) for item in order] == sorted(lines.index(item) for item in order)
    for verbatim in [
        "Add reading streaks",
        "Show consecutive reading days on the shelf page.",
        "- Streak resets could discourage readers.",
        "- Missing a day resets the streak.",
        "- Push notifications",
        "- UNVERIFIED_EXTERNAL_DEPENDENCY: none",
    ]:
        assert verbatim in lines
    assert "このプロダクト判断は、実装の書き込み承認・agent:ready の付与・Fleet ポリシーの上書きを行いません。" in lines
    assert lines[-1].startswith("この判断のあと: 承認は監査用にプロダクト handoff の確認だけを記録します。")
    assert "Consequence:" not in text
    assert _labels(presentation) == ["✅ 承認", "❌ 却下", "⏸ 保留"]


def test_human_authored_summary_keeps_unknown_prose_verbatim():
    summary = [
        "Product Decision — HABIT Operations Loop V1",
        "",
        "Product: example-habit-tracker",
        "Proposal: HABIT-OPS-V1",
        "Work item: GOAL-IDEA-2026-002-HABIT-OPS-V1",
        "",
        "Decision: DEC-HABIT-OPS-V1-R2",
        "Previous decision DEC-HABIT-OPS-V1 was invalidated and is not an approval.",
        "This card starts with no choice.",
        "",
        "An unverified dependency cannot enable live Publish.",
        "APPROVE selects this goal and continues toward Issue Ready.",
        "REJECT skips this goal. No Issue is created.",
        "DEFER parks this goal. No Issue is created.",
        "This decision does not create a GitHub Issue, add agent:ready, or start implementation.",
    ]
    context = _product_context(decision_id="DEC-HABIT-OPS-V1-R2", approval_summary=summary)
    text, _presentation, _locale = present_discord_decision(
        "\n".join(summary), build_m8_button_presentation(context), context=context
    )
    lines = text.split("\n")
    assert lines[0] == "🎯 プロダクト方針の確認 — HABIT Operations Loop V1"
    assert "提案ID: `HABIT-OPS-V1`" in lines
    assert "作業項目: `GOAL-IDEA-2026-002-HABIT-OPS-V1`" in lines
    assert "判断ID: `DEC-HABIT-OPS-V1-R2`" in lines
    assert "Previous decision DEC-HABIT-OPS-V1 was invalidated and is not an approval." in lines
    assert "An unverified dependency cannot enable live Publish." in lines
    assert "承認すると、このゴールを選択して Issue Ready へ進みます。" in lines
    assert "この判断では GitHub Issue の作成・agent:ready の付与・実装の開始は行いません。" in lines
    assert "Add reading streaks" not in text


def test_recovery_card_is_japanese():
    context = build_recovery_decision_context(
        incident_key="abc123",
        repository="kyamada1928/BookShelf",
        reason="scanner-stale",
        stage="WAITING_COMPLETION",
        last_completed={"issue_number": 12, "pull_request_number": 13},
        candidates=[{"repository": "kyamada1928/BookShelf"}],
    )
    text, presentation, locale = present_discord_decision(
        "\n".join(context["approval_summary"]), build_recovery_button_presentation(context)
    )
    assert locale == "ja-JP"
    lines = text.split("\n")
    assert lines[0] == "♻️ 復旧の確認"
    for expected in [
        "Loopが停止しています。",
        "停止段階: `WAITING_COMPLETION`",
        "理由: `scanner-stale`",
        "最後に完了したもの:",
        "Issue #12",
        "PR #13（`MERGED`）",
        "自動復旧は安全ではないため実行していません。",
        "Repository 候補:",
        "- kyamada1928/BookShelf",
        "[✅ 復旧を承認] 復旧 watcher を1回だけ再実行します（再照合）。",
        "[❌ 中止] オペレーターが介入するまで Loop を停止したままにします。",
    ]:
        assert expected in lines
    assert _labels(presentation) == ["✅ 復旧を承認", "❌ 中止"]
    assert _values_and_styles(presentation) == _values_and_styles(build_recovery_button_presentation(context))


def test_completion_feedback_card_is_japanese():
    context = build_decision_context(
        identity={
            "product_id": "BOOKSHELF",
            "issue_number": 77,
            "pull_request_number": 78,
            "merge_sha": "0123456789abcdef0123",
            "completion_key": "ck",
            "work_item_id": "PV1-BOOKSHELF",
            "repository": "kyamada1928/BookShelf",
        },
        handoff={"title": "BookShelf"},
        proposal={
            "source_ac_id": "AC3",
            "proposal_id": "PV1-NEXT-AC3",
            "title": "Export reading log",
            "objective": "Allow CSV export.",
            "acceptance_criteria": ["CSV includes title and date."],
        },
        source_run="production-v1-run-completion",
    )
    text, presentation, _locale = present_discord_decision(
        "\n".join(context["approval_summary"]), build_m8_button_presentation(context), context=context
    )
    lines = text.split("\n")
    assert lines[0] == "🔄 次の改善候補の確認"
    for expected in [
        "完了: Issue #77 / PR #78（`MERGED`）",
        "マージ SHA: `0123456789ab`",
        "次のスライス案:",
        "Export reading log",
        "目的: Allow CSV export.",
        "主な受け入れ条件:",
        "- CSV includes title and date.",
        "- UNVERIFIED_EXTERNAL_DEPENDENCY は未検証のまま維持します",
        "承認すると、この次のスライスの Issue Ready へ進みます。",
        "却下すると、Issue を作成せずにこの候補をスキップします。",
    ]:
        assert expected in lines
    assert _labels(presentation) == ["✅ 次へ進む", "❌ 却下", "⏸ 保留"]


def test_free_text_that_looks_like_a_field_stays_verbatim():
    text = "\n".join(
        [
            "Production V1 — Issue Review",
            "",
            "Product: BookShelf",
            "Run: #006",
            "",
            "Proposal:",
            "Decision: let readers pick a shelf order",
            "",
            "Goal:",
            "Stage: beta rollout behind a flag",
            "",
            "Risk:",
            "Reason: Supabase RLS may block reads",
            "",
            "Scope:",
            "Proposal: small",
        ]
    )
    rendered, _presentation, _locale = present_discord_decision(text, _issue_ready_presentation("production-v1-run-006"))
    lines = rendered.split("\n")
    for verbatim in [
        "Decision: let readers pick a shelf order",
        "Stage: beta rollout behind a flag",
        "Reason: Supabase RLS may block reads",
        "Proposal: small",
    ]:
        assert verbatim in lines
    assert "停止段階" not in rendered and "理由:" not in rendered and "提案ID" not in rendered


def test_kind_specific_fields_only_apply_to_their_card_kind():
    product = _product_context()
    rendered, _presentation, _locale = present_discord_decision(
        "Stage: draft\nReason: user research\nDecision: something else", build_m8_button_presentation(product)
    )
    lines = rendered.split("\n")
    assert "Stage: draft" in lines
    assert "Reason: user research" in lines
    assert "Decision: something else" in lines


def test_injected_facts_never_push_canonical_safety_lines_out_of_the_message():
    context = _product_context()
    context["proposal"] = {
        **context["proposal"],
        "objective": "o" * 900,
        "risks": [f"risk {i} " + "r" * 120 for i in range(6)],
        "acceptance_criteria": [f"ac {i} " + "a" * 120 for i in range(8)],
        "out_of_scope": [f"oos {i} " + "x" * 80 for i in range(4)],
    }
    text, _presentation, _locale = present_discord_decision(
        live_trial_prompt(context), build_m8_button_presentation(context), context=context
    )
    assert len(text) <= DISCORD_MESSAGE_LIMIT
    assert "判断ID: `DEC-PV1-007-PRODUCT-001`" in text
    assert "このプロダクト判断は、実装の書き込み承認・agent:ready の付与・Fleet ポリシーの上書きを行いません。" in text
    assert "この判断のあと: 承認は監査用にプロダクト handoff の確認だけを記録します。" in text
    assert "…（提案の詳細は長いため一部省略しました。全文は idea-foundry の判断 artifact にあります）" in text


def test_no_usable_buttons_replacement_prefix_is_japanese():
    prefix = "Replacement Issue Review — same run, same gate. Previous message had no usable buttons."
    text, _presentation, _locale = present_discord_decision(_slice_issue_ready_text(prefix), _issue_ready_presentation())
    assert text.split("\n")[0] == "🔁 Issue作成の確認（再送）— 同じ Run・同じゲートです。前回のメッセージには使えるボタンがありませんでした。"


@pytest.mark.parametrize(
    "presentation",
    [
        None,
        {"blocks": []},
        {"blocks": [{"type": "buttons", "buttons": [{"label": "x", "value": "ak:v1:approve:x"}]}]},
        {
            "blocks": [
                {
                    "type": "buttons",
                    "buttons": [
                        {"label": "a", "value": "m8:v1:approve:DEC-OPR-1"},
                        {"label": "b", "value": "pv1:issue:ready:run-1"},
                    ],
                }
            ]
        },
    ],
)
def test_unrecognized_cards_fall_back_to_canonical_english(presentation):
    seen = []
    text, shown, locale = present_discord_decision("Decision: x", presentation, on_fallback=seen.append)
    assert (text, shown, locale) == ("Decision: x", presentation, "en")
    assert len(seen) == 1


def test_rendering_failure_falls_back_without_raising(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("render failed")

    monkeypatch.setattr(discord_presentation, "localize_decision_text", boom)
    presentation = _issue_ready_presentation()
    text, shown, locale = present_discord_decision("Production V1 — Issue Review", presentation)
    assert (text, shown, locale) == ("Production V1 — Issue Review", presentation, "en")


def test_english_locale_is_passthrough():
    presentation = _issue_ready_presentation()
    assert present_discord_decision("Production V1 — Issue Review", presentation, locale="en") == (
        "Production V1 — Issue Review",
        presentation,
        "en",
    )


def _discord_env(tmp_path, monkeypatch):
    _set_authority("discord")
    monkeypatch.setenv("IDEA_FOUNDRY_FLEET_REGISTRY", str(_registry(tmp_path)))
    monkeypatch.setenv("OPENCLAW_CONFIG_PATH", str(tmp_path / "missing-openclaw.json"))


def _sent(argv):
    return argv[argv.index("--message") + 1], json.loads(argv[argv.index("--presentation") + 1])


def test_discord_send_uses_japanese_text_and_labels_with_unchanged_identity(tmp_path, monkeypatch):
    _discord_env(tmp_path, monkeypatch)
    runner = RecordingRunner(openclaw_discord_send_stdout("1560000000000000300"))
    presentation = _issue_ready_presentation()
    original = copy.deepcopy(presentation)
    reference = send_prompt_via_openclaw(_slice_issue_ready_text(), target=None, runner=runner, presentation=presentation)
    assert presentation == original
    assert reference["provider"] == "discord" and reference["channelId"] == IF_CHANNEL
    assert reference["fingerprint"] == decision_fingerprint(original)
    message, sent = _sent(runner.calls[0])
    assert message.startswith("📋 Issue作成の確認（Production V1）")
    assert _labels(sent) == ["✅ Issue作成を承認", "❌ 却下", "♻️ 重複として記録", "⏸ 保留"]
    assert _values_and_styles(sent) == _values_and_styles(original)


def test_discord_send_enriches_product_decision_from_context(tmp_path, monkeypatch):
    _discord_env(tmp_path, monkeypatch)
    runner = RecordingRunner(openclaw_discord_send_stdout("1560000000000000301"))
    context = _product_context()
    send_prompt_via_openclaw(
        live_trial_prompt(context),
        target=None,
        runner=runner,
        presentation=build_m8_button_presentation(context),
        decision_context=context,
    )
    message, _sent_presentation = _sent(runner.calls[0])
    assert "提案:\nAdd reading streaks" in message
    assert "判断ID: `DEC-PV1-007-PRODUCT-001`" in message


def test_discord_send_falls_back_to_english_when_rendering_fails(tmp_path, monkeypatch):
    _discord_env(tmp_path, monkeypatch)
    monkeypatch.setattr(discord_presentation, "localize_decision_text", lambda *_a, **_k: 1 / 0)
    runner = RecordingRunner(openclaw_discord_send_stdout("1560000000000000302"))
    presentation = _issue_ready_presentation()
    reference = send_prompt_via_openclaw(_slice_issue_ready_text(), target=None, runner=runner, presentation=presentation)
    assert reference["messageId"] == "1560000000000000302"
    message, sent = _sent(runner.calls[0])
    assert message == _slice_issue_ready_text()
    assert sent == presentation


def test_long_japanese_card_is_bounded_with_a_japanese_mark(tmp_path, monkeypatch):
    _discord_env(tmp_path, monkeypatch)
    runner = RecordingRunner(openclaw_discord_send_stdout("1560000000000000303"))
    long_text = _slice_issue_ready_text() + "\n" + "x" * 5000
    send_prompt_via_openclaw(long_text, target=None, runner=runner, presentation=_issue_ready_presentation())
    message, _sent_presentation = _sent(runner.calls[0])
    assert len(message) <= DISCORD_MESSAGE_LIMIT
    assert message.endswith(DISCORD_TRUNCATION_MARK_JA)


def test_discord_send_without_presentation_sends_the_canonical_text(tmp_path, monkeypatch):
    _discord_env(tmp_path, monkeypatch)
    runner = RecordingRunner(openclaw_discord_send_stdout("1560000000000000304"))
    send_prompt_via_openclaw("Decision: x", target=None, runner=runner, presentation=None)
    argv = runner.calls[0]
    assert argv[argv.index("--message") + 1] == "Decision: x"
    assert "--presentation" not in argv


def test_telegram_send_is_unchanged(tmp_path):
    runner = RecordingRunner(json.dumps({"messageId": 703}))
    context = _product_context()
    presentation = build_m8_button_presentation(context)
    reference = send_prompt_via_openclaw(
        live_trial_prompt(context), target="8000000001", runner=runner, presentation=presentation, decision_context=context
    )
    assert reference == {"provider": "telegram", "messageId": "703"}
    argv = runner.calls[0]
    assert argv[argv.index("--channel") + 1] == "telegram"
    assert argv[argv.index("--message") + 1] == live_trial_prompt(context)
    assert json.loads(argv[argv.index("--presentation") + 1]) == presentation
