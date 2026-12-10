import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path


IDEATION_AGENTS = ("heretic", "cross-domain", "human-behavior", "device-capability")
IDEATION_REQUIRED_FIELDS = (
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
INVALID_OUTPUT_EVIDENCE_LIMIT = 32_768
IDEATION_AGENT_PREFIXES = {"heretic": "H", "cross-domain": "C", "human-behavior": "B", "device-capability": "D"}
REUSABLE_CATEGORIES = (
    "human psychology",
    "interaction mechanism",
    "time structure",
    "device / sensor reinterpretation",
    "social structure",
    "reward structure",
    "worldview",
    "shareable artifact",
)


class RunInputError(ValueError):
    pass


class AgentOutputError(ValueError):
    pass


CODEX_ERROR_CATEGORIES = (
    "CODEX_NOT_AUTHENTICATED",
    "CODEX_BINARY_OR_VERSION_MISMATCH",
    "INVALID_CLI_ARGUMENTS",
    "INTERACTIVE_CONFIRMATION_BLOCK",
    "OUTPUT_FORMAT_OR_PARSE_FAILURE",
    "TIMEOUT",
    "ENVIRONMENT_BINDING_FAILURE",
    "WORKTREE_OR_CWD_FAILURE",
    "OTHER",
)


@dataclass(frozen=True)
class RunContext:
    run_id: str
    path: Path


def _write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _slug(text):
    if re.search(r"iphone", text, re.IGNORECASE):
        return "iphone"
    ascii_words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(ascii_words[:4]) or "theme"


def _validate_theme(payload):
    required = ("theme", "target_user", "desired_experience")
    for key in required:
        if not str(payload.get(key, "")).strip():
            raise RunInputError(f"missing required theme field: {key}")
    for key in ("constraints", "prohibited_patterns", "evaluation_priorities"):
        if not isinstance(payload.get(key), list) or not payload[key]:
            raise RunInputError(f"expected non-empty list: {key}")


def initialize_run(runs_root, theme_payload, today=None):
    _validate_theme(theme_payload)
    runs_root = Path(runs_root)
    prefix = today or date.today().isoformat()
    base = f"{prefix}-{_slug(theme_payload['theme'])}"
    run_id = base
    suffix = 2
    while (runs_root / run_id).exists():
        run_id = f"{base}-{suffix}"
        suffix += 1
    run_path = runs_root / run_id
    (run_path / "input").mkdir(parents=True)
    (run_path / "markdown").mkdir()
    _write_json(run_path / "input" / "theme.json", theme_payload)
    _write_json(run_path / "state.json", {"run_id": run_id, "status": "initialized"})
    return RunContext(run_id, run_path)


def build_brief(theme_payload):
    _validate_theme(theme_payload)
    brief = {
        "theme": theme_payload["theme"],
        "target_user": theme_payload["target_user"],
        "desired_experience": theme_payload["desired_experience"],
        "constraints": theme_payload["constraints"],
        "prohibited_patterns": theme_payload["prohibited_patterns"],
        "evaluation_priorities": theme_payload["evaluation_priorities"],
        "assumptions": theme_payload.get("assumptions", ["MVP must validate the core experience within 14 days."]),
    }
    brief["ideation_agent_context"] = {
        "theme": brief["theme"],
        "target_user": brief["target_user"],
        "desired_experience": brief["desired_experience"],
        "constraints": brief["constraints"],
        "prohibited_patterns": brief["prohibited_patterns"],
        "evaluation_priorities": brief["evaluation_priorities"],
        "assumptions": brief["assumptions"],
    }
    return brief


def _validate_idea(agent, item):
    if item.get("source_agent") != agent:
        raise AgentOutputError("source_agent does not match agent")
    required = ("id", "title", "one_line", "core_experience", "target_user", "target_moment", "novel_element")
    missing = [key for key in required if not item.get(key)]
    if missing:
        raise AgentOutputError(f"missing idea fields: {missing}")
    if not item.get("required_capabilities") or not item.get("risks"):
        raise AgentOutputError("idea requires capabilities and risks")


def _validate_idea_collection(agent, ideas):
    if not isinstance(ideas, list):
        raise AgentOutputError("idea output must be a list")
    if not ideas:
        raise AgentOutputError("empty idea output")
    for item in ideas:
        _validate_idea(agent, item)


def merge_and_dedupe(agent_outputs):
    merged = []
    by_title = {}
    order = 1
    for agent, ideas in agent_outputs.items():
        for item in ideas:
            _validate_idea(agent, item)
            key = re.sub(r"[^a-z0-9]+", "", item["title"].lower())
            provenance = {"agent": agent, "original_id": item["id"]}
            if key in by_title:
                existing = by_title[key]
                existing["merged_provenance"].append(provenance)
                existing["duplicate_merge_reason"] = "Title-level duplicate retained as merged provenance."
                continue
            new_item = dict(item)
            new_item["id"] = f"G-{order:03d}"
            new_item["original_id"] = item["id"]
            new_item["origin_agent"] = agent
            new_item["generation_index"] = order
            new_item["final_candidate_allowed"] = True
            new_item["merged_provenance"] = [provenance]
            new_item["duplicate_merge_reason"] = ""
            by_title[key] = new_item
            merged.append(new_item)
            order += 1
    return merged


def exclude_first_30(merged):
    graveyard = []
    for item in merged[:30]:
        item["final_candidate_allowed"] = False
        graveyard.append(
            {
                "idea_id": item["id"],
                "title": item["title"],
                "exclusion_reason": "Excluded by generation order; analyzed for second-generation reuse.",
                "interesting_elements": [item["novel_element"], item["core_experience"]],
                "reusable_potential": f"Recombine the {item['novel_element']} with later candidate mechanics.",
            }
        )
    return [item for item in merged if item["final_candidate_allowed"]], graveyard


def extract_reusable_parts(graveyard):
    source_ids = [item["idea_id"] for item in graveyard[:5]] or ["G-000"]
    parts = []
    for index, category in enumerate(REUSABLE_CATEGORIES, start=1):
        parts.append(
            {
                "part_id": f"RP-{index:02d}",
                "category": category,
                "description": f"A reusable {category} pattern distilled from excluded early ideas.",
                "source_idea_ids": source_ids,
                "why_interesting": "It preserves a surprising element without preserving the full first-wave idea.",
                "possible_recombination_directions": [
                    "Attach it to a later permitted idea.",
                    "Invert its timing, reward, or social visibility.",
                ],
            }
        )
    return parts


def mutate_ideas(candidates, parts, count=18):
    if not candidates or not parts or count <= 0:
        return []
    mutations = []
    mutation_types = ("Stranger", "Humaner", "Recombined")
    for index in range(1, count + 1):
        base = candidates[(index - 1) % len(candidates)]
        part = parts[(index - 1) % len(parts)]
        mtype = mutation_types[(index - 1) % len(mutation_types)]
        mutations.append(
            {
                "id": f"M-{index:02d}",
                "title": f"{mtype}: {base['title']}",
                "one_line": f"{base['one_line']} mutated through {part['category']}.",
                "source_agent": "mutation",
                "core_experience": f"{base['core_experience']} with a {mtype.lower()} shift.",
                "target_user": base["target_user"],
                "target_moment": base["target_moment"],
                "novel_element": f"{mtype} use of {part['description']}",
                "required_capabilities": base["required_capabilities"],
                "risks": base["risks"],
                "final_candidate_allowed": True,
                "origin_idea_ids": [base["id"]],
                "reusable_parts": [part["part_id"]],
                "mutation_type": mtype,
                "lineage": {"base_idea_id": base["id"], "reusable_part_ids": [part["part_id"]]},
            }
        )
    return mutations


def review_cliches(mutated, force_reject=False):
    reviews = []
    for index, item in enumerate(mutated, start=1):
        decision = "REJECT" if force_reject else ("PASS" if index <= 8 else "REVISE" if index <= 10 else "REJECT")
        reviews.append(
            {
                "idea_id": item["id"],
                "originality": 10 - (index % 3),
                "experience_novelty": 9 - (index % 2),
                "iphone_necessity": 7,
                "shareability": 9 - (index % 4),
                "retention_potential": 6 + (index % 3),
                "implementation_risk": 3 + (index % 4),
                "cliche_risk": 3 if decision == "PASS" else 7,
                "decision": decision,
                "reason": "Selected for a concrete, non-generic iPhone experience." if decision != "REJECT" else "Too close to a familiar mobile pattern.",
            }
        )
    return reviews


def productize(shortlist, reviews):
    review_scores = {item["idea_id"]: item for item in reviews}
    products = []
    for index, idea in enumerate(shortlist, start=1):
        scores = review_scores[idea["id"]]
        products.append(
            {
                "product_id": f"IDEA-2026-{index:03d}",
                "source_idea_id": idea["id"],
                "title": idea["title"],
                "one_line_concept": idea["one_line"],
                "target_user": idea["target_user"],
                "usage_moment": idea["target_moment"],
                "core_novelty": idea["novel_element"],
                "first_experience": f"The first use creates a visible surprise from {idea['target_moment']}.",
                "retention_reason": "The experience changes with context instead of asking for daily check-ins.",
                "shareable_output": "A compact artifact that can be shown without becoming a generic feed.",
                "mvp_scope": ["single iPhone prototype", "manual seed content", "local analytics"],
                "out_of_scope": ["monetization", "public social network", "generic chat"],
                "technical_approach": {
                    "platform": "iOS",
                    "client": "Swift prototype",
                    "backend": "none for validation",
                    "storage": "local device storage",
                    "required_capabilities": idea["required_capabilities"],
                    "required_permissions": [],
                },
                "validation_plan": {
                    "hypothesis": "Users will remember and share the surprise moment.",
                    "method": "two-week concierge or TestFlight prototype",
                    "target_participants": "8-12 target users",
                    "timebox_days": 14,
                    "evidence_to_collect": ["repeat use", "share attempts", "qualitative recall"],
                },
                "success_criteria": ["5 of 10 participants repeat the core action"],
                "kill_criteria": ["fewer than 2 participants recall the experience after 48 hours"],
                "technical_risks": ["permission friction"],
                "demand_risks": ["novelty may fade quickly"],
                "scores": {
                    "originality": scores["originality"],
                    "shareability": scores["shareability"],
                    "fast_validation": 11 - scores["implementation_risk"],
                },
            }
        )
    return products


def select_final_three(products):
    categories = (
        ("Most Original", "originality"),
        ("Most Shareable", "shareability"),
        ("Fastest Validation", "fast_validation"),
    )
    selected = []
    used = set()
    for category, score in categories:
        ranked = sorted(products, key=lambda p: p["scores"][score], reverse=True)
        product = next((item for item in ranked if item["product_id"] not in used), ranked[0])
        used.add(product["product_id"])
        selected.append(
            {
                "category": category,
                "product": product,
                "why_selected": f"Highest available fit for {category}.",
                "core_experience": product.get("first_experience", product.get("core_novelty", "")),
                "MVP": product.get("mvp_scope", []),
                "main_risk": (product.get("demand_risks") or product.get("technical_risks") or ["unknown"])[0],
                "validation": product.get("validation_plan", {}),
                "comparison": "Selected by category-specific strength, not aggregate top-three scoring.",
            }
        )
    return selected


class FakeAgentAdapter:
    def __init__(self, fail_first_agents=None, reject_first_review=False):
        self.fail_first_agents = set(fail_first_agents or [])
        self.reject_first_review = reject_first_review
        self.calls = {}

    def generate_ideas(self, agent, brief, feedback=None):
        self.calls[agent] = self.calls.get(agent, 0) + 1
        if agent in self.fail_first_agents and self.calls[agent] == 1:
            return [{"bad": "shape"}]
        return [_fake_idea(agent, index) for index in range(1, 13)]


class CodexCliAgentAdapter:
    def __init__(self, codex_command=("codex", "exec"), work_dir=None, runner=None, timeout_seconds=120):
        self.codex_command = tuple(codex_command)
        self.work_dir = Path(work_dir) if work_dir is not None else Path.cwd()
        self.runner = runner or subprocess.run
        self.timeout_seconds = timeout_seconds
        self.last_raw_output = None

    def generate_ideas(self, agent, brief, feedback=None):
        self.last_raw_output = None
        prompt = _codex_ideation_prompt(agent, brief, feedback=feedback)
        with tempfile.TemporaryDirectory(prefix="idea-foundry-codex-") as tmpdir:
            output_path = Path(tmpdir) / "last-message.json"
            command = self.codex_command + (
                "--cd",
                str(self.work_dir),
                "--skip-git-repo-check",
                "--output-last-message",
                str(output_path),
                "-",
            )
            try:
                result = self.runner(
                    command,
                    cwd=self.work_dir,
                    input=prompt,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                    timeout=self.timeout_seconds,
                )
            except subprocess.TimeoutExpired as exc:
                stderr = _sanitize_codex_text(getattr(exc, "stderr", ""))
                raise AgentOutputError(
                    _codex_error_message(agent, "TIMEOUT", "timeout while waiting for codex cli", stderr=stderr)
                ) from exc

            if result.returncode != 0:
                stderr = _sanitize_codex_text(result.stderr)
                category = _classify_codex_failure(stderr, returncode=result.returncode)
                raise AgentOutputError(
                    _codex_error_message(agent, category, "codex cli exited before structured output", stderr=stderr)
                )
            output = output_path.read_text(encoding="utf-8") if output_path.exists() else result.stdout
        self.last_raw_output = output
        try:
            payload = json.loads(output)
        except json.JSONDecodeError as exc:
            raise AgentOutputError(
                _codex_error_message(
                    agent,
                    "OUTPUT_FORMAT_OR_PARSE_FAILURE",
                    f"codex cli returned non-json final message: {exc}",
                )
            ) from exc
        if not isinstance(payload, list):
            raise AgentOutputError(
                _codex_error_message(agent, "OUTPUT_FORMAT_OR_PARSE_FAILURE", "codex cli returned non-array output")
            )
        return payload


def _sanitize_codex_text(text):
    text = "" if text is None else str(text)
    text = re.sub(r"sk-[A-Za-z0-9_-]+", "[REDACTED_SECRET]", text)
    text = re.sub(
        r"(?i)(token|api[_-]?key|authorization|session|credential|cookie)(=|:)\S+",
        r"\1\2[REDACTED_SECRET]",
        text,
    )
    text = re.sub(r"(?i)(authorization:\s*bearer\s+)\S+", r"\1[REDACTED_SECRET]", text)
    return text.strip()


def _classify_codex_failure(stderr, returncode=None):
    text = (stderr or "").lower()
    if "not authenticated" in text or "please login" in text or "log in" in text:
        return "CODEX_NOT_AUTHENTICATED"
    if "invalid option" in text or "unexpected argument" in text or "unrecognized option" in text:
        return "INVALID_CLI_ARGUMENTS"
    if "app-server" in text or "path aliases" in text or "operation not permitted" in text:
        return "ENVIRONMENT_BINDING_FAILURE"
    if "permission denied" in text or "working directory" in text or "trust" in text:
        return "WORKTREE_OR_CWD_FAILURE"
    if "confirm" in text or "approval" in text or "interactive" in text:
        return "INTERACTIVE_CONFIRMATION_BLOCK"
    if returncode == 127 or "command not found" in text or "no such file or directory" in text:
        return "CODEX_BINARY_OR_VERSION_MISMATCH"
    return "OTHER"


def _codex_error_message(agent, category, stage, stderr=""):
    if category not in CODEX_ERROR_CATEGORIES:
        category = "OTHER"
    parts = [f"codex cli failed for {agent}", f"category={category}", f"stage={stage}"]
    if stderr:
        parts.append(f"stderr={stderr}")
    return "; ".join(parts)


def _ideation_output_example(agent):
    return [
        {
            "id": f"{IDEATION_AGENT_PREFIXES[agent]}-01",
            "title": "Example title",
            "one_line": "One-line concept",
            "core_experience": "Core experience",
            "target_user": "Specific target user",
            "target_moment": "Specific moment",
            "novel_element": "What makes this non-obvious",
            "source_agent": agent,
            "required_capabilities": ["notifications"],
            "risks": ["may feel too subtle"],
            "final_candidate_allowed": True,
        }
    ]


def _ideation_repair_feedback(agent, exc):
    return "\n".join(
        [
            "previous output failed validation",
            f"missing/invalid fields: {exc}",
            "required field list: " + ", ".join(IDEATION_REQUIRED_FIELDS),
            f"source_agent must be exactly {agent}",
            "valid object example:",
            json.dumps(_ideation_output_example(agent), ensure_ascii=False, indent=2),
            "return a COMPLETE replacement JSON array",
            "do not return patch, diff, or explanation",
            "Do not wrap the JSON array in Markdown fences.",
        ]
    )


def _invalid_output_evidence_name(agent, attempt):
    return f"{agent.upper().replace('-', '_')}_ATTEMPT_{attempt}_INVALID_OUTPUT.txt"


def _write_invalid_ideation_evidence(run_path, agent, attempt, adapter, ideas):
    raw = getattr(adapter, "last_raw_output", None)
    if raw is None:
        try:
            raw = json.dumps(ideas, ensure_ascii=False, indent=2)
        except TypeError:
            raw = str(ideas)
    text = _sanitize_codex_text(raw).encode("utf-8")[:INVALID_OUTPUT_EVIDENCE_LIMIT].decode("utf-8", errors="replace")
    if text and not text.endswith("\n"):
        text += "\n"
    (Path(run_path) / _invalid_output_evidence_name(agent, attempt)).write_text(text, encoding="utf-8")


def _codex_ideation_prompt(agent, brief, feedback=None):
    body = {
        "agent": agent,
        "allowed_context": brief,
        "output_schema": "schemas/idea.schema.json",
        "required_idea_fields": {
            "id": "non-empty string",
            "title": "non-empty string",
            "one_line": "non-empty string",
            "core_experience": "non-empty string",
            "target_user": "non-empty string",
            "target_moment": "non-empty string",
            "novel_element": "non-empty string",
            "source_agent": f"exactly {agent}",
            "required_capabilities": "non-empty string array",
            "risks": "non-empty string array",
            "final_candidate_allowed": "boolean",
        },
        "output_example": _ideation_output_example(agent),
        "requirements": [
            "Generate 12 independent product ideas.",
            f"Set source_agent exactly to {agent}.",
            "Each idea object must include non-empty id, title, one_line, core_experience, target_user, target_moment, novel_element, source_agent, required_capabilities, risks, and final_candidate_allowed.",
            "Return only a JSON array.",
            "Do not wrap the JSON array in Markdown fences.",
            "Do not include explanation text.",
            "The output_example is a schema illustration only; do not copy its content.",
            "Do not edit files, run repository commands, or call product implementation pipelines.",
        ],
    }
    if feedback:
        body["repair_feedback"] = feedback
    return json.dumps(body, ensure_ascii=False, indent=2)


def _fake_idea(agent, index):
    return {
        "id": f"{IDEATION_AGENT_PREFIXES[agent]}-{index:02d}",
        "title": f"{agent} coincidence {index}",
        "one_line": f"An iPhone moment that makes ordinary routines feel coincidental {index}.",
        "source_agent": agent,
        "core_experience": "A small unexpected prompt appears at a precise routine moment.",
        "target_user": "urban iPhone users",
        "target_moment": "between routine daily tasks",
        "novel_element": f"coincidence mechanic {index}",
        "required_capabilities": ["notifications", "motion context"],
        "risks": ["could feel random instead of meaningful"],
        "final_candidate_allowed": True,
    }


def _markdown(title, payload):
    return f"# {title}\n\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```\n"


def run_new_product_poc(runs_root, theme_payload, adapter=None, today=None):
    adapter = adapter or FakeAgentAdapter()
    started = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    context = initialize_run(runs_root, theme_payload, today=today)
    brief = build_brief(theme_payload)
    _write_json(context.path / "00_BRIEF.json", brief)
    (context.path / "markdown" / "00_BRIEF.md").write_text(_markdown("Brief", brief), encoding="utf-8")

    agent_outputs = {}
    retries = {}
    failures = {}
    for offset, agent in enumerate(IDEATION_AGENTS, start=1):
        ideas = adapter.generate_ideas(agent, brief["ideation_agent_context"])
        try:
            _validate_idea_collection(agent, ideas)
        except AgentOutputError as exc:
            _write_invalid_ideation_evidence(context.path, agent, 1, adapter, ideas)
            retries[agent] = 1
            ideas = adapter.generate_ideas(
                agent,
                brief["ideation_agent_context"],
                feedback=_ideation_repair_feedback(agent, exc),
            )
            try:
                _validate_idea_collection(agent, ideas)
            except AgentOutputError as retry_exc:
                _write_invalid_ideation_evidence(context.path, agent, 2, adapter, ideas)
                failures[agent] = str(retry_exc)
                ideas = []
        agent_outputs[agent] = ideas
        _write_json(context.path / f"{offset:02d}_{agent.upper().replace('-', '_')}_IDEAS.json", ideas)

    merged = merge_and_dedupe(agent_outputs)
    remaining, graveyard = exclude_first_30(merged)
    parts = extract_reusable_parts(graveyard)
    mutation_sources = remaining or merged
    downstream_stage_status = {"mutation": "not_reached", "cliche_review": "not_reached", "productizer": "not_reached"}
    if not mutation_sources:
        mutated = []
        reviews = []
        shortlist = []
        products = []
        final_report = {
            "final_3": [],
            "status": "FAILED_CONTROLLED",
            "failure_reason": "No usable ideation output remained after bounded retries.",
        }
    else:
        mutated = mutate_ideas(mutation_sources, parts)
        downstream_stage_status["mutation"] = "passed"
        reviews = review_cliches(mutated, force_reject=getattr(adapter, "reject_first_review", False))
        downstream_stage_status["cliche_review"] = "passed"
        if all(item["decision"] == "REJECT" for item in reviews):
            retries["cliche_review"] = 1
            mutated = mutate_ideas(mutation_sources, parts, count=18)
            reviews = review_cliches(mutated, force_reject=False)
        shortlist_ids = {item["idea_id"] for item in reviews if item["decision"] in ("PASS", "REVISE")}
        shortlist = [item for item in mutated if item["id"] in shortlist_ids][:10]
        products = productize(shortlist, reviews)
        downstream_stage_status["productizer"] = "passed" if products else "not_reached"
        final_report = {"final_3": select_final_three(products), "status": "READY_FOR_HUMAN_REVIEW"}

    artifacts = [
        ("05_RAW_IDEAS", merged, "Raw Ideas"),
        ("06_IDEA_GRAVEYARD", graveyard, "Idea Graveyard"),
        ("07_REUSABLE_PARTS", parts, "Reusable Parts"),
        ("08_MUTATED_IDEAS", mutated, "Mutated Ideas"),
        ("09_CLICHE_REVIEW", reviews, "Cliche Review"),
        ("10_SHORTLIST", shortlist, "Shortlist"),
        ("11_PRODUCTIZED_IDEAS", products, "Productized Ideas"),
        ("12_FINAL_REPORT", final_report, "Final Report"),
    ]
    for name, payload, title in artifacts:
        _write_json(context.path / f"{name}.json", payload)
        if name in {"05_RAW_IDEAS", "06_IDEA_GRAVEYARD", "07_REUSABLE_PARTS", "09_CLICHE_REVIEW", "11_PRODUCTIZED_IDEAS", "12_FINAL_REPORT"}:
            (context.path / "markdown" / f"{name}.md").write_text(_markdown(title, payload), encoding="utf-8")

    summary = {
        "run_id": context.run_id,
        "theme": theme_payload["theme"],
        "status": final_report["status"],
        "start": started,
        "finish": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "agent_execution_status": {agent: ("failed" if agent in failures else "passed") for agent in IDEATION_AGENTS},
        "initial_idea_count": sum(len(items) for items in agent_outputs.values()),
        "deduped_count": len(merged),
        "excluded_count": len(graveyard),
        "reusable_part_count": len(parts),
        "mutated_count": len(mutated),
        "shortlist_count": len(shortlist),
        "productized_count": len(products),
        "final_3": [item["product"]["title"] for item in final_report["final_3"]],
        "retries": retries,
        "failures": failures,
        "downstream_stage_status": downstream_stage_status,
        "known_limitations": ["Fake adapter is deterministic; production Codex invocation adapter is replaceable."],
        "verification": ["Schema-like structural checks run in-process."],
        "recommended_next_action": "Human review, then M3 New Product PoC Evaluation.",
    }
    _write_json(context.path / "RUN_SUMMARY.json", summary)
    (context.path / "RUN_SUMMARY.md").write_text(_markdown("Run Summary", summary), encoding="utf-8")
    return {"run_id": context.run_id, "run_path": str(context.path), "summary": summary, "final_report": final_report}
