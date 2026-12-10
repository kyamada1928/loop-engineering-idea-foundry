import json
import subprocess
from pathlib import Path

import pytest

from scripts.new_product_poc import (
    AgentOutputError,
    CodexCliAgentAdapter,
    FakeAgentAdapter,
    RunInputError,
    _codex_ideation_prompt,
    _ideation_output_example,
    _validate_idea,
    build_brief,
    exclude_first_30,
    extract_reusable_parts,
    initialize_run,
    merge_and_dedupe,
    mutate_ideas,
    run_new_product_poc,
    select_final_three,
)


def theme_payload():
    return {
        "theme": "日常生活の中に小さな偶然を増やすiPhoneプロダクト",
        "target_user": "urban iPhone users",
        "desired_experience": "ordinary days feel lightly surprising",
        "constraints": ["consumer iPhone product", "solo/small-team MVP"],
        "prohibited_patterns": ["generic AI chat", "generic HABIT", "generic habit tracker"],
        "evaluation_priorities": ["originality", "shareability", "fast validation"],
    }


def idea(agent, index, title=None):
    prefixes = {
        "heretic": "H",
        "cross-domain": "C",
        "human-behavior": "B",
        "device-capability": "D",
        "mutation": "M",
    }
    return {
        "id": f"{prefixes[agent]}-{index:02d}",
        "title": title or f"{agent} idea {index}",
        "one_line": f"A specific iPhone experience {index}",
        "source_agent": agent,
        "core_experience": f"Experience {index}",
        "target_user": "urban iPhone users",
        "target_moment": "between routine daily tasks",
        "novel_element": f"novel mechanism {index}",
        "required_capabilities": ["notifications"],
        "risks": ["may feel too subtle"],
        "final_candidate_allowed": True,
    }


class SequenceAgentAdapter:
    def __init__(self, responses):
        self.responses = {agent: list(items) for agent, items in responses.items()}
        self.calls = {}
        self.feedback = {}

    def generate_ideas(self, agent, brief, feedback=None):
        self.calls[agent] = self.calls.get(agent, 0) + 1
        self.feedback.setdefault(agent, []).append(feedback)
        responses = self.responses.get(agent)
        if responses:
            return responses.pop(0)
        return [idea(agent, index) for index in range(1, 13)]


def test_initialize_run_validates_input_and_avoids_duplicate_ids(tmp_path):
    root = tmp_path / "runs"
    first = initialize_run(root, theme_payload(), today="2026-07-31")
    second = initialize_run(root, theme_payload(), today="2026-07-31")

    assert first.run_id == "2026-07-31-iphone"
    assert second.run_id == "2026-07-31-iphone-2"
    assert (first.path / "input" / "theme.json").exists()
    assert (first.path / "state.json").exists()

    bad = theme_payload()
    bad["theme"] = ""
    with pytest.raises(RunInputError):
        initialize_run(tmp_path / "bad", bad, today="2026-07-31")


def test_brief_hides_downstream_rules_from_ideation_agents():
    brief = build_brief(theme_payload())

    forbidden = str(brief["ideation_agent_context"])
    assert "first 30" not in forbidden.lower()
    assert "cliche" not in forbidden.lower()
    assert brief["theme"] == theme_payload()["theme"]


def test_merge_dedupe_preserves_order_and_provenance():
    agent_outputs = {
        "heretic": [idea("heretic", 1, "Pocket omen")],
        "cross-domain": [idea("cross-domain", 1, "Pocket omen")],
        "human-behavior": [idea("human-behavior", 1, "Mood detour")],
    }

    merged = merge_and_dedupe(agent_outputs)

    assert [item["generation_index"] for item in merged] == [1, 2]
    assert merged[0]["id"] == "G-001"
    assert merged[0]["original_id"] == "H-01"
    assert merged[0]["merged_provenance"][1]["original_id"] == "C-01"
    assert "duplicate" in merged[0]["duplicate_merge_reason"].lower()


def test_first_30_exclusion_marks_graveyard_without_deleting():
    ideas = [idea("heretic", i) for i in range(1, 36)]
    merged = merge_and_dedupe({"heretic": ideas})

    remaining, graveyard = exclude_first_30(merged)

    assert len(remaining) == 5
    assert len(graveyard) == 30
    assert merged[0]["final_candidate_allowed"] is False
    assert graveyard[0]["interesting_elements"]
    assert graveyard[0]["reusable_potential"]


def test_reusable_parts_have_required_categories_and_sources():
    merged = merge_and_dedupe({"heretic": [idea("heretic", i) for i in range(1, 32)]})
    _, graveyard = exclude_first_30(merged)

    parts = extract_reusable_parts(graveyard)

    assert len(parts) == 8
    assert {part["category"] for part in parts} == {
        "human psychology",
        "interaction mechanism",
        "time structure",
        "device / sensor reinterpretation",
        "social structure",
        "reward structure",
        "worldview",
        "shareable artifact",
    }
    assert all(part["source_idea_ids"] for part in parts)


def test_e2e_fake_agents_handles_retry_failure_all_reject_and_final_three(tmp_path):
    payload = theme_payload()
    adapter = FakeAgentAdapter(
        fail_first_agents={"cross-domain"},
        reject_first_review=True,
    )

    result = run_new_product_poc(tmp_path / "runs", payload, adapter=adapter, today="2026-07-31")

    assert result["summary"]["initial_idea_count"] >= 40
    assert result["summary"]["excluded_count"] == 30
    assert 15 <= result["summary"]["mutated_count"] <= 30
    assert 6 <= result["summary"]["shortlist_count"] <= 10
    assert result["summary"]["productized_count"] == result["summary"]["shortlist_count"]
    assert [item["category"] for item in result["final_report"]["final_3"]] == [
        "Most Original",
        "Most Shareable",
        "Fastest Validation",
    ]
    assert result["summary"]["retries"]["cross-domain"] == 1
    assert result["summary"]["retries"]["cliche_review"] == 1
    assert (Path(result["run_path"]) / "12_FINAL_REPORT.json").exists()
    assert (Path(result["run_path"]) / "markdown" / "12_FINAL_REPORT.md").exists()


def test_new_product_behavior_unchanged_after_existing_product_handoff(tmp_path):
    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=FakeAgentAdapter(), today="2026-07-31")

    assert result["summary"]["run_id"] == "2026-07-31-iphone"
    assert result["summary"]["productized_count"] == result["summary"]["shortlist_count"]
    assert [item["category"] for item in result["final_report"]["final_3"]] == [
        "Most Original",
        "Most Shareable",
        "Fastest Validation",
    ]


def test_final_selection_prefers_distinct_category_winners():
    products = []
    for idx in range(1, 5):
        products.append(
            {
                "product_id": f"IDEA-2026-{idx:03d}",
                "source_idea_id": f"M-{idx:02d}",
                "title": f"Product {idx}",
                "one_line_concept": "concept",
                "core_novelty": "novel",
                "mvp_scope": ["prototype"],
                "validation_plan": {"method": "concierge", "timebox_days": 14},
                "scores": {"originality": 10, "shareability": 10 - idx, "fast_validation": idx},
            }
        )

    selected = select_final_three(products)

    assert len({item["product"]["product_id"] for item in selected}) == 3
    assert selected[0]["category"] == "Most Original"


def test_codex_cli_adapter_invokes_real_cli_with_limited_context(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))

        class Result:
            returncode = 0
            stdout = "[" + __import__("json").dumps(idea("heretic", 1)) + "]"
            stderr = ""

        return Result()

    adapter = CodexCliAgentAdapter(codex_command=("codex", "exec"), work_dir=tmp_path, runner=runner)
    ideas = adapter.generate_ideas("heretic", build_brief(theme_payload())["ideation_agent_context"])

    assert ideas[0]["source_agent"] == "heretic"
    command = calls[0][0]
    assert command[:2] == ("codex", "exec")
    assert command[-1] == "-"
    assert "--cd" in command
    assert str(tmp_path) in command
    assert "--skip-git-repo-check" in command
    assert "--output-last-message" in command
    assert calls[0][1]["cwd"] == tmp_path
    prompt = calls[0][1]["input"]
    assert "First 30" not in prompt
    assert "past-products" not in prompt
    assert "Return only a JSON array" in prompt


def test_codex_cli_adapter_parses_structured_final_message_file(tmp_path):
    def runner(command, **kwargs):
        output_path = Path(command[command.index("--output-last-message") + 1])
        output_path.write_text(json.dumps([idea("heretic", 1)]), encoding="utf-8")

        class Result:
            returncode = 0
            stdout = "non-json progress text"
            stderr = ""

        return Result()

    adapter = CodexCliAgentAdapter(codex_command=("codex", "exec"), work_dir=tmp_path, runner=runner)

    assert adapter.generate_ideas("heretic", build_brief(theme_payload())["ideation_agent_context"])[0]["id"] == "H-01"


def test_codex_cli_adapter_sanitizes_stderr_and_classifies_nonzero_exit(tmp_path):
    def runner(command, **kwargs):
        class Result:
            returncode = 1
            stdout = ""
            stderr = "error: invalid option --bad token=sk-abc123SECRETXYZ"

        return Result()

    adapter = CodexCliAgentAdapter(codex_command=("codex", "exec", "--bad"), work_dir=tmp_path, runner=runner)

    with pytest.raises(AgentOutputError) as excinfo:
        adapter.generate_ideas("heretic", build_brief(theme_payload())["ideation_agent_context"])

    message = str(excinfo.value)
    assert "INVALID_CLI_ARGUMENTS" in message
    assert "sk-abc123SECRETXYZ" not in message
    assert "[REDACTED_SECRET]" in message


def test_codex_cli_adapter_classifies_missing_authentication(tmp_path):
    def runner(command, **kwargs):
        class Result:
            returncode = 1
            stdout = ""
            stderr = "not authenticated; please login with ChatGPT"

        return Result()

    adapter = CodexCliAgentAdapter(work_dir=tmp_path, runner=runner)

    with pytest.raises(AgentOutputError) as excinfo:
        adapter.generate_ideas("heretic", build_brief(theme_payload())["ideation_agent_context"])

    assert "CODEX_NOT_AUTHENTICATED" in str(excinfo.value)


def test_codex_cli_adapter_classifies_environment_initialization_failure(tmp_path):
    def runner(command, **kwargs):
        class Result:
            returncode = 1
            stdout = ""
            stderr = "failed to initialize in-process app-server client: Operation not permitted (os error 1)"

        return Result()

    adapter = CodexCliAgentAdapter(work_dir=tmp_path, runner=runner)

    with pytest.raises(AgentOutputError) as excinfo:
        adapter.generate_ideas("heretic", build_brief(theme_payload())["ideation_agent_context"])

    assert "ENVIRONMENT_BINDING_FAILURE" in str(excinfo.value)


def test_codex_cli_adapter_classifies_malformed_output_without_fallback(tmp_path):
    def runner(command, **kwargs):
        class Result:
            returncode = 0
            stdout = "not json"
            stderr = ""

        return Result()

    adapter = CodexCliAgentAdapter(work_dir=tmp_path, runner=runner)

    with pytest.raises(AgentOutputError) as excinfo:
        adapter.generate_ideas("heretic", build_brief(theme_payload())["ideation_agent_context"])

    assert "OUTPUT_FORMAT_OR_PARSE_FAILURE" in str(excinfo.value)
    assert "fake" not in str(excinfo.value).lower()


def test_codex_cli_adapter_classifies_timeout(tmp_path):
    def runner(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"], stderr="timed out with token=secretvalue1234567890")

    adapter = CodexCliAgentAdapter(work_dir=tmp_path, runner=runner, timeout_seconds=3)

    with pytest.raises(AgentOutputError) as excinfo:
        adapter.generate_ideas("heretic", build_brief(theme_payload())["ideation_agent_context"])

    message = str(excinfo.value)
    assert "TIMEOUT" in message
    assert "secretvalue1234567890" not in message


def test_common_runner_retries_cli_adapter_failures_once(tmp_path):
    calls = []
    agent_call_counts = {}

    def runner(command, **kwargs):
        calls.append(command)
        agent = json.loads(kwargs["input"])["agent"]
        agent_call_counts[agent] = agent_call_counts.get(agent, 0) + 1

        class Result:
            returncode = 0
            stdout = json.dumps([{"bad": "shape"}] if agent_call_counts[agent] == 1 else [idea(agent, 1)])
            stderr = ""

        return Result()

    adapter = CodexCliAgentAdapter(work_dir=tmp_path, runner=runner)
    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    assert result["summary"]["retries"] == {
        agent: 1 for agent in ("heretic", "cross-domain", "human-behavior", "device-capability")
    }
    assert len(calls) == 8


def test_empty_ideation_output_retries_once_and_accepts_success(tmp_path):
    adapter = SequenceAgentAdapter({"heretic": [[], [idea("heretic", 1)]]})

    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    assert adapter.calls["heretic"] == 2
    assert result["summary"]["retries"]["heretic"] == 1
    assert result["summary"]["agent_execution_status"]["heretic"] == "passed"
    assert result["summary"]["initial_idea_count"] == 37
    assert "empty idea output" in adapter.feedback["heretic"][1]


def test_repeated_empty_ideation_output_records_agent_failure_without_fake_fallback(tmp_path):
    adapter = SequenceAgentAdapter({"heretic": [[], []]})

    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    assert adapter.calls["heretic"] == 2
    assert result["summary"]["retries"]["heretic"] == 1
    assert result["summary"]["agent_execution_status"]["heretic"] == "failed"
    assert result["summary"]["failures"]["heretic"] == "empty idea output"
    assert result["summary"]["initial_idea_count"] == 36


def test_partial_empty_ideation_failure_preserves_usable_outputs_and_continues(tmp_path):
    adapter = SequenceAgentAdapter({"heretic": [[], []]})

    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    assert result["summary"]["status"] == "READY_FOR_HUMAN_REVIEW"
    assert result["summary"]["agent_execution_status"]["heretic"] == "failed"
    assert result["summary"]["agent_execution_status"]["cross-domain"] == "passed"
    assert result["summary"]["initial_idea_count"] == 36
    assert result["summary"]["deduped_count"] == 36
    assert result["summary"]["mutated_count"] == 18
    assert result["summary"]["productized_count"] > 0


def test_all_empty_ideation_terminates_cleanly_before_downstream_agents(tmp_path):
    responses = {agent: [[], []] for agent in ("heretic", "cross-domain", "human-behavior", "device-capability")}
    adapter = SequenceAgentAdapter(responses)

    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    assert result["summary"]["status"] == "FAILED_CONTROLLED"
    assert set(result["summary"]["failures"]) == {"heretic", "cross-domain", "human-behavior", "device-capability"}
    assert result["summary"]["initial_idea_count"] == 0
    assert result["summary"]["mutated_count"] == 0
    assert result["summary"]["shortlist_count"] == 0
    assert result["summary"]["productized_count"] == 0
    assert result["summary"]["downstream_stage_status"] == {
        "mutation": "not_reached",
        "cliche_review": "not_reached",
        "productizer": "not_reached",
    }
    assert result["final_report"]["final_3"] == []


def test_mutation_empty_candidates_returns_empty_list_without_modulo_error():
    assert mutate_ideas([], extract_reusable_parts([])) == []


REQUIRED_IDEA_FIELDS = (
    "id",
    "title",
    "one_line",
    "core_experience",
    "target_user",
    "target_moment",
    "novel_element",
    "source_agent",
    "required_capabilities",
    "risks",
    "final_candidate_allowed",
)


def _invalid_missing_title_target_user(agent):
    item = idea(agent, 1)
    del item["title"]
    del item["target_user"]
    return [item]


def test_codex_ideation_prompt_inlines_required_fields_and_source_agent():
    prompt = _codex_ideation_prompt("heretic", build_brief(theme_payload())["ideation_agent_context"])
    payload = json.loads(prompt)

    for field in REQUIRED_IDEA_FIELDS:
        assert field in prompt
    assert payload["agent"] == "heretic"
    assert "exactly heretic" in json.dumps(payload)
    assert any("source_agent" in str(item) and "heretic" in str(item) for item in payload["requirements"])
    example = payload["output_example"][0]
    assert example["source_agent"] == "heretic"
    assert example["id"].startswith("H-")
    for field in REQUIRED_IDEA_FIELDS:
        assert example.get(field) or example.get(field) is False
    _validate_idea("heretic", example)
    assert example == _ideation_output_example("heretic")[0]
    assert "Return only a JSON array" in prompt
    assert "Markdown" in prompt or "markdown" in prompt.lower()


def test_retry_prompt_includes_missing_fields_and_complete_replacement_contract(tmp_path):
    adapter = SequenceAgentAdapter({"heretic": [_invalid_missing_title_target_user("heretic"), [idea("heretic", 1)]]})

    run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    retry_feedback = adapter.feedback["heretic"][1]
    assert retry_feedback
    assert "previous output failed validation" in retry_feedback
    assert "title" in retry_feedback
    assert "target_user" in retry_feedback
    for field in REQUIRED_IDEA_FIELDS:
        assert field in retry_feedback
    assert "COMPLETE replacement JSON array" in retry_feedback
    assert "patch" in retry_feedback.lower()
    assert "diff" in retry_feedback.lower()
    assert "explanation" in retry_feedback.lower()


def test_missing_title_target_user_retries_once_and_accepts_valid_replacement(tmp_path):
    adapter = SequenceAgentAdapter({"heretic": [_invalid_missing_title_target_user("heretic"), [idea("heretic", 1)]]})

    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    assert adapter.calls["heretic"] == 2
    assert result["summary"]["retries"]["heretic"] == 1
    assert result["summary"]["agent_execution_status"]["heretic"] == "passed"
    assert "heretic" not in result["summary"]["failures"]
    assert result["summary"]["status"] == "READY_FOR_HUMAN_REVIEW"


def test_repeated_missing_title_target_user_records_controlled_agent_failure(tmp_path):
    adapter = SequenceAgentAdapter(
        {"heretic": [_invalid_missing_title_target_user("heretic"), _invalid_missing_title_target_user("heretic")]}
    )

    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")

    assert adapter.calls["heretic"] == 2
    assert result["summary"]["retries"]["heretic"] == 1
    assert result["summary"]["agent_execution_status"]["heretic"] == "failed"
    assert "title" in result["summary"]["failures"]["heretic"]
    assert "target_user" in result["summary"]["failures"]["heretic"]
    assert result["summary"]["status"] == "READY_FOR_HUMAN_REVIEW"
    assert result["summary"]["agent_execution_status"]["cross-domain"] == "passed"


def test_invalid_output_evidence_is_written_and_sanitized(tmp_path):
    secret = "sk-secretvalue1234567890"
    attempts = {"heretic": 0}

    def runner(command, **kwargs):
        attempts["heretic"] += 1
        item = idea("heretic", 1)
        if attempts["heretic"] == 1:
            del item["title"]
            del item["target_user"]
            item["one_line"] = f"token={secret}"
            payload = [item]
        else:
            payload = [idea("heretic", 1)]

        class Result:
            returncode = 0
            stdout = json.dumps(payload)
            stderr = ""

        return Result()

    adapter = CodexCliAgentAdapter(work_dir=tmp_path, runner=runner)
    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")
    run_path = Path(result["run_path"])
    evidence = run_path / "HERETIC_ATTEMPT_1_INVALID_OUTPUT.txt"

    assert evidence.exists()
    text = evidence.read_text(encoding="utf-8")
    assert secret not in text
    assert "[REDACTED_SECRET]" in text
    assert not (run_path / "HERETIC_ATTEMPT_2_INVALID_OUTPUT.txt").exists()
    assert result["summary"]["retries"]["heretic"] == 1
    assert result["summary"]["agent_execution_status"]["heretic"] == "passed"


def test_both_invalid_attempts_write_sanitized_evidence_without_secrets(tmp_path):
    secret = "sk-secretvalue1234567890"
    heretic_attempts = {"count": 0}

    def runner(command, **kwargs):
        agent = json.loads(kwargs["input"])["agent"]
        if agent == "heretic":
            heretic_attempts["count"] += 1
            item = idea("heretic", heretic_attempts["count"])
            del item["title"]
            del item["target_user"]
            item["one_line"] = f"Authorization: Bearer {secret}"
            payload = [item]
        else:
            payload = [idea(agent, 1)]

        class Result:
            returncode = 0
            stdout = json.dumps(payload)
            stderr = ""

        return Result()

    adapter = CodexCliAgentAdapter(work_dir=tmp_path, runner=runner)
    result = run_new_product_poc(tmp_path / "runs", theme_payload(), adapter=adapter, today="2026-07-31")
    run_path = Path(result["run_path"])

    first = (run_path / "HERETIC_ATTEMPT_1_INVALID_OUTPUT.txt").read_text(encoding="utf-8")
    second = (run_path / "HERETIC_ATTEMPT_2_INVALID_OUTPUT.txt").read_text(encoding="utf-8")
    assert secret not in first
    assert secret not in second
    assert "[REDACTED_SECRET]" in first
    assert "[REDACTED_SECRET]" in second
    assert result["summary"]["failures"]["heretic"]
