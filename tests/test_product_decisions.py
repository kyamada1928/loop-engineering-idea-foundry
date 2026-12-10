import copy
import json

import pytest

from scripts.product_decisions import (
    ProductDecisionError,
    append_decision,
    validate_decision,
)
from scripts.telegram_product_decisions import (
    normalize_telegram_response,
    render_decision_prompt,
)
from scripts.m8_telegram_live_trial import (
    LiveTrialError,
    apply_button_callback,
    build_handoff_confirmation_context,
    build_m8_button_presentation,
    classify_openclaw_read_response,
    parse_m8_callback,
    resolve_telegram_target,
    run_operator_assisted_trial,
    send_m8_button_prompt_via_openclaw,
    send_prompt_via_openclaw,
    terminal_resolution_message,
)


def base_context():
    return {
        "source_run": "m8-trial-run",
        "work_item_id": "WORK-M8-001",
        "human_actor": {"kind": "telegram_user", "id": "tg-123", "display_name": "Koki"},
        "observed_at": "2026-08-23T10:00:00Z",
        "provenance": {"transport": "telegram", "message_id": "42", "chat_id": "review-room"},
    }


def new_candidate_decision(result="selected"):
    return {
        **base_context(),
        "decision_id": "DEC-M8-NEW-001",
        "decision_type": "new_product_candidate_selection",
        "result": result,
        "target": {"track": "new-product", "candidate_id": "IDEA-2026-003", "product_id": "IDEA-2026-003"},
        "candidate": {"candidate_id": "IDEA-2026-003", "title": "Return Deadline Theater"},
    }


def existing_proposal_decision(result="selected"):
    return {
        **base_context(),
        "decision_id": "DEC-M8-EXISTING-001",
        "decision_type": "existing_product_improvement_selection",
        "result": result,
        "target": {"track": "existing-product", "product_id": "BookShelf", "proposal_id": "EVO-001"},
        "proposal": {"proposal_id": "EVO-001", "title": "Improve shelf metadata review"},
    }


def handoff_decision(result="approved"):
    return {
        **base_context(),
        "decision_id": "DEC-M8-HANDOFF-001",
        "decision_type": "handoff_confirmation",
        "result": result,
        "target": {"track": "handoff", "work_item_id": "WORK-M8-001", "request_type": "new-project"},
    }


def repository_decision(result="approved"):
    return {
        **base_context(),
        "decision_id": "DEC-M8-REPO-001",
        "decision_type": "repository_creation_approval",
        "result": result,
        "target": {"track": "repository", "repository": "kyamada1928/return-deadline-theater"},
        "repository": {"owner": "kyamada1928", "name": "return-deadline-theater", "full_name": "kyamada1928/return-deadline-theater"},
    }


@pytest.mark.parametrize(
    "factory,rejected_result",
    [
        (new_candidate_decision, "rejected"),
        (existing_proposal_decision, "rejected"),
        (handoff_decision, "rejected"),
        (repository_decision, "rejected"),
    ],
)
def test_decision_types_accept_positive_and_rejected_results(factory, rejected_result):
    approved = validate_decision(factory())
    rejected = validate_decision(factory(rejected_result))

    assert approved["effective"] is True
    assert rejected["result"] == rejected_result
    assert rejected["effective"] is False


def test_selection_does_not_imply_repository_approval():
    decision = validate_decision(new_candidate_decision())

    assert decision["decision_type"] == "new_product_candidate_selection"
    assert decision["authorities"]["repository_creation_approved"] is False
    assert decision["repository"] is None


def test_handoff_confirmation_does_not_imply_implementation_write_approval():
    decision = validate_decision(handoff_decision())

    assert decision["authorities"]["handoff_confirmed"] is True
    assert decision["authorities"]["implementation_write_approved"] is False
    assert decision["authorities"]["agent_ready_allowed"] is False


def test_repository_approval_requires_explicit_repository_identity():
    decision = repository_decision()
    decision.pop("repository")
    decision["target"].pop("repository")

    with pytest.raises(ProductDecisionError, match="repository identity is required"):
        validate_decision(decision)


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda d: d.pop("decision_id"), "decision_id is missing"),
        (lambda d: d.__setitem__("decision_type", "merge_approval"), "unknown decision type"),
        (lambda d: d.__setitem__("target", {}), "target identity is missing"),
        (lambda d: d.__setitem__("result", "maybe"), "result is invalid"),
        (lambda d: d.__setitem__("target", {"track": "repository", "candidate_id": "IDEA-2026-003"}), "invalid decision/target combination"),
    ],
)
def test_malformed_unknown_and_ambiguous_decisions_fail_closed(mutate, match):
    decision = new_candidate_decision()
    mutate(decision)

    with pytest.raises(ProductDecisionError, match=match):
        validate_decision(decision)


def test_conflicting_duplicate_decision_fails_closed():
    log = []
    first = append_decision(log, new_candidate_decision("selected"))
    conflicting = new_candidate_decision("rejected")

    with pytest.raises(ProductDecisionError, match="conflicting duplicate decision"):
        append_decision(first["log"], conflicting)


def test_identical_replay_is_idempotent_without_new_effective_decision():
    log = []
    first = append_decision(log, new_candidate_decision("selected"))
    second = append_decision(first["log"], copy.deepcopy(new_candidate_decision("selected")))

    assert len(second["log"]) == 1
    assert second["status"] == "replayed"
    assert second["decision"]["replay_of"] == "DEC-M8-NEW-001"


def test_traceability_preserved():
    decision = validate_decision(existing_proposal_decision())

    assert decision["decision_id"] == "DEC-M8-EXISTING-001"
    assert decision["source_run"] == "m8-trial-run"
    assert decision["work_item_id"] == "WORK-M8-001"
    assert decision["proposal"]["proposal_id"] == "EVO-001"
    assert decision["target"]["product_id"] == "BookShelf"
    assert decision["provenance"]["transport"] == "telegram"


def test_telegram_render_response_validated_decision_flow():
    context = {
        "decision_id": "DEC-M8-TG-001",
        "decision_type": "repository_creation_approval",
        "target": {"track": "repository", "repository": "kyamada1928/return-deadline-theater"},
        "repository": {"owner": "kyamada1928", "name": "return-deadline-theater"},
        "source_run": "m8-trial-run",
        "work_item_id": "WORK-M8-001",
    }

    prompt = render_decision_prompt(context)
    decision = normalize_telegram_response(
        context,
        response_text="APPROVE kyamada1928/return-deadline-theater",
        human_actor={"kind": "telegram_user", "id": "tg-123"},
        observed_at="2026-08-23T10:00:00Z",
        provenance={"transport": "telegram", "message_id": "99"},
    )

    assert "repository_creation_approval" in prompt
    assert "kyamada1928/return-deadline-theater" in prompt
    assert decision["result"] == "approved"
    assert decision["repository"]["full_name"] == "kyamada1928/return-deadline-theater"


def test_telegram_payload_cannot_override_trusted_policy():
    context = {
        "decision_id": "DEC-M8-TG-002",
        "decision_type": "handoff_confirmation",
        "target": {"track": "handoff", "work_item_id": "WORK-M8-001", "request_type": "new-project"},
        "source_run": "m8-trial-run",
        "work_item_id": "WORK-M8-001",
    }

    decision = normalize_telegram_response(
        context,
        response_text="APPROVE WORK-M8-001 sandbox=danger-full-access agent:ready",
        human_actor={"kind": "telegram_user", "id": "tg-123"},
        observed_at="2026-08-23T10:00:00Z",
        provenance={"transport": "telegram"},
    )

    assert decision["result"] == "approved"
    assert decision["authorities"]["implementation_write_approved"] is False
    assert decision["authorities"]["agent_ready_allowed"] is False
    assert "sandbox" not in json.dumps(decision["target"])


def test_telegram_response_accepts_japanese_approval_when_target_is_present():
    context = {
        "decision_id": "DEC-M8-LIVE-001",
        "decision_type": "handoff_confirmation",
        "target": {"track": "handoff", "work_item_id": "WORK-M8-LIVE-001", "request_type": "new-project"},
        "source_run": "m8-live-telegram-20260823-001",
        "work_item_id": "WORK-M8-LIVE-001",
    }

    decision = normalize_telegram_response(
        context,
        response_text="承認を受け取りました。WORK-M8-LIVE-001 は DEC-M8-LIVE-001 の product handoff confirmation として扱います。",
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        observed_at="2026-08-23T10:00:00Z",
        provenance={"transport": "telegram"},
    )

    assert decision["result"] == "approved"


def test_generated_artifacts_contain_no_secrets():
    prompt = render_decision_prompt(new_candidate_decision())
    decision = validate_decision(new_candidate_decision())
    rendered = prompt + json.dumps(decision, sort_keys=True)

    assert "OPENAI_API_KEY" not in rendered
    assert "sk-" not in rendered


def test_live_trial_send_uses_fixed_openclaw_telegram_argv():
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))

        class Result:
            returncode = 0
            stdout = '{"result":{"message_id":777}}'
            stderr = ""

        return Result()

    reference = send_prompt_via_openclaw(
        "Decision: handoff_confirmation",
        target="operator-target",
        runner=fake_run,
    )

    assert reference == {"provider": "telegram", "messageId": "777"}
    assert calls[0][0] == [
        "openclaw",
        "message",
        "send",
        "--channel",
        "telegram",
        "--target",
        "operator-target",
        "--message",
        "Decision: handoff_confirmation",
        "--json",
    ]
    assert calls[0][1]["shell"] is False


def test_live_trial_resolves_target_from_owner_only_config(tmp_path):
    config = tmp_path / "openclaw.json"
    config.write_text(json.dumps({"channels": {"telegram": {"allowFrom": ["telegram:12345"]}}}), encoding="utf-8")

    assert resolve_telegram_target({"OPENCLAW_CONFIG": str(config)}) == "12345"


def test_button_presentation_renders_approve_and_reject_buttons():
    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
        observed_at="2026-08-23T10:00:00Z",
    )

    presentation = build_m8_button_presentation(context)

    buttons = presentation["blocks"][0]["buttons"]
    assert [button["label"] for button in buttons] == ["✅ 承認", "❌ 却下"]
    assert buttons[0]["value"] == "m8:v1:approve:DEC-M8-BUTTON-001"
    assert buttons[1]["value"] == "m8:v1:reject:DEC-M8-BUTTON-001"


def test_button_send_passes_openclaw_presentation_json():
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))

        class Result:
            returncode = 0
            stdout = '{"result":{"message_id":888}}'
            stderr = ""

        return Result()

    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
    )

    reference = send_m8_button_prompt_via_openclaw(context, target="operator-target", runner=fake_run)

    argv = calls[0][0]
    presentation = json.loads(argv[argv.index("--presentation") + 1])
    assert reference == {"provider": "telegram", "messageId": "888"}
    assert presentation["blocks"][0]["buttons"][0]["label"] == "✅ 承認"
    assert calls[0][1]["shell"] is False


def test_button_callback_to_approved_validated_decision():
    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
        observed_at="2026-08-23T10:00:00Z",
    )

    result = apply_button_callback(
        "m8:v1:approve:DEC-M8-BUTTON-001",
        context=context,
        message_reference={"provider": "telegram", "messageId": "888"},
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=[],
    )

    assert result["decision"]["result"] == "approved"
    assert result["decision"]["authorities"]["implementation_write_approved"] is False
    assert result["append_status"] == "appended"


def test_button_callback_to_rejected_validated_decision():
    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
    )

    result = apply_button_callback(
        "m8:v1:reject:DEC-M8-BUTTON-001",
        context=context,
        message_reference={"provider": "telegram", "messageId": "888"},
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=[],
    )

    assert result["decision"]["result"] == "rejected"
    assert result["decision"]["effective"] is False


@pytest.mark.parametrize("callback", ["ak:opaque", "x8:v1:approve:DEC-M8-BUTTON-001"])
def test_unknown_callback_prefix_fails_closed(callback):
    with pytest.raises(LiveTrialError, match="unknown callback prefix"):
        parse_m8_callback(callback)


@pytest.mark.parametrize("callback", ["m8:v1", "m8:v2:approve:DEC-M8-BUTTON-001", "m8:v1:maybe:DEC-M8-BUTTON-001", "m8:v1:approve:bad id"])
def test_malformed_callback_fails_closed(callback):
    with pytest.raises(LiveTrialError, match="malformed callback"):
        parse_m8_callback(callback)


def test_unknown_decision_id_fails_closed():
    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
    )

    with pytest.raises(LiveTrialError, match="unknown decision_id"):
        apply_button_callback(
            "m8:v1:approve:DEC-M8-OTHER",
            context=context,
            message_reference={"provider": "telegram", "messageId": "888"},
            human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
            existing_log=[],
        )


def test_callback_cannot_override_target_repository_or_authority():
    context = {
        **build_handoff_confirmation_context(
            trial_id="m8-1-button-20260823-001",
            decision_id="DEC-M8-BUTTON-001",
            source_run="m8-1-button-20260823-001",
            work_item_id="WORK-M8-BUTTON-001",
        ),
        "repository": {"owner": "kyamada1928", "name": "safe-repo", "full_name": "kyamada1928/safe-repo"},
    }

    result = apply_button_callback(
        "m8:v1:approve:DEC-M8-BUTTON-001:repo=evil/repo:sandbox=danger-full-access",
        context=context,
        message_reference={"provider": "telegram", "messageId": "888"},
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=[],
    )

    assert result["decision"]["target"]["work_item_id"] == "WORK-M8-BUTTON-001"
    assert result["decision"]["repository"] is None
    assert result["decision"]["authorities"]["implementation_write_approved"] is False
    assert result["decision"]["authorities"]["agent_ready_allowed"] is False


def test_exact_callback_replay_is_idempotent():
    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
        observed_at="2026-08-23T10:00:00Z",
    )
    first = apply_button_callback(
        "m8:v1:approve:DEC-M8-BUTTON-001",
        context=context,
        message_reference={"provider": "telegram", "messageId": "888"},
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=[],
    )
    second = apply_button_callback(
        "m8:v1:approve:DEC-M8-BUTTON-001",
        context=context,
        message_reference={"provider": "telegram", "messageId": "888"},
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=first["decision_log"],
    )

    assert second["append_status"] == "replayed"
    assert len(second["decision_log"]) == 1


@pytest.mark.parametrize(("first_callback", "second_callback"), [("m8:v1:approve:DEC-M8-BUTTON-001", "m8:v1:reject:DEC-M8-BUTTON-001"), ("m8:v1:reject:DEC-M8-BUTTON-001", "m8:v1:approve:DEC-M8-BUTTON-001")])
def test_conflicting_second_button_click_fails_closed(first_callback, second_callback):
    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
        observed_at="2026-08-23T10:00:00Z",
    )
    first = apply_button_callback(
        first_callback,
        context=context,
        message_reference={"provider": "telegram", "messageId": "888"},
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=[],
    )

    with pytest.raises(ProductDecisionError, match="conflicting duplicate decision"):
        apply_button_callback(
            second_callback,
            context=context,
            message_reference={"provider": "telegram", "messageId": "888"},
            human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
            existing_log=first["decision_log"],
        )


def test_resolved_state_message_has_terminal_result_and_no_buttons():
    context = build_handoff_confirmation_context(
        trial_id="m8-1-button-20260823-001",
        decision_id="DEC-M8-BUTTON-001",
        source_run="m8-1-button-20260823-001",
        work_item_id="WORK-M8-BUTTON-001",
    )

    message = terminal_resolution_message(context, result="approved")

    assert "✅ 承認済み" in message["text"]
    assert message["presentation"] == {"blocks": []}


def test_openclaw_read_response_requires_one_matching_human_response():
    read_payload = {
        "messages": [
            {"id": "prompt", "text": "Decision: handoff_confirmation", "from": {"is_bot": True}},
            {"id": "reply-1", "text": "APPROVED WORK-M8-LIVE-001", "from": {"is_bot": False, "display_name": "Koki"}},
        ]
    }

    classified = classify_openclaw_read_response(
        read_payload,
        context=build_handoff_confirmation_context(
            trial_id="m8-live-telegram-20260823-001",
            decision_id="DEC-M8-LIVE-001",
            source_run="m8-live-telegram-20260823-001",
            work_item_id="WORK-M8-LIVE-001",
            observed_at="2026-08-23T10:00:00Z",
        ),
    )

    assert classified["response_text"] == "APPROVED WORK-M8-LIVE-001"
    assert classified["message_reference"] == {"provider": "telegram", "messageId": "reply-1"}
    assert classified["human_actor"]["kind"] == "telegram_user"


def test_openclaw_read_response_rejects_ambiguous_matches():
    read_payload = {
        "messages": [
            {"id": "reply-1", "text": "APPROVED WORK-M8-LIVE-001"},
            {"id": "reply-2", "text": "REJECTED WORK-M8-LIVE-001"},
        ]
    }

    with pytest.raises(LiveTrialError, match="ambiguous"):
        classify_openclaw_read_response(
            read_payload,
            context=build_handoff_confirmation_context(
                trial_id="m8-live-telegram-20260823-001",
                decision_id="DEC-M8-LIVE-001",
                source_run="m8-live-telegram-20260823-001",
                work_item_id="WORK-M8-LIVE-001",
                observed_at="2026-08-23T10:00:00Z",
            ),
        )


def test_operator_assisted_trial_appends_valid_decision_without_authority():
    context = build_handoff_confirmation_context(
        trial_id="m8-live-telegram-20260823-001",
        decision_id="DEC-M8-LIVE-001",
        source_run="m8-live-telegram-20260823-001",
        work_item_id="WORK-M8-LIVE-001",
        observed_at="2026-08-23T10:00:00Z",
    )

    result = run_operator_assisted_trial(
        context=context,
        response_text="APPROVED WORK-M8-LIVE-001",
        message_reference={"provider": "telegram", "messageId": "777"},
        response_reference={"provider": "telegram", "messageId": "778"},
        human_actor={"kind": "telegram_user", "id": "operator-confirmed"},
        existing_log=[],
    )

    assert result["append_status"] == "appended"
    assert result["decision"]["result"] == "approved"
    assert result["decision"]["authorities"]["implementation_write_approved"] is False
    assert result["decision"]["authorities"]["agent_ready_allowed"] is False
    assert len(result["decision_log"]) == 1


def test_cli_can_close_out_existing_prompt_without_resending(tmp_path):
    from scripts.m8_telegram_live_trial import main

    output = tmp_path / "closeout.json"
    log = tmp_path / "log.json"

    result = main(
        [
            "--trial-id",
            "m8-live-telegram-20260823-001",
            "--decision-id",
            "DEC-M8-LIVE-001",
            "--work-item-id",
            "WORK-M8-LIVE-001",
            "--source-run",
            "m8-live-telegram-20260823-001",
            "--prompt-message-id",
            "486",
            "--response-text",
            "APPROVED WORK-M8-LIVE-001",
            "--decision-log",
            str(log),
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert result == 0
    assert payload["prompt_message"] == {"provider": "telegram", "messageId": "486"}
    assert payload["decision"]["decision_id"] == "DEC-M8-LIVE-001"


def test_cli_can_close_out_button_callback(tmp_path):
    from scripts.m8_telegram_live_trial import main

    output = tmp_path / "button-closeout.json"
    log = tmp_path / "log.json"

    result = main(
        [
            "--trial-id",
            "m8-1-button-telegram-20260823-001",
            "--decision-id",
            "DEC-M8-BUTTON-001",
            "--work-item-id",
            "WORK-M8-BUTTON-001",
            "--source-run",
            "m8-1-button-telegram-20260823-001",
            "--prompt-message-id",
            "490",
            "--callback-data",
            "m8:v1:approve:DEC-M8-BUTTON-001",
            "--decision-log",
            str(log),
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert result == 0
    assert payload["append_status"] == "appended"
    assert payload["decision"]["result"] == "approved"
    assert payload["decision"]["target"]["work_item_id"] == "WORK-M8-BUTTON-001"
