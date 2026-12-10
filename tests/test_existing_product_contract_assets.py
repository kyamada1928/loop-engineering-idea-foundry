from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "agents"
TEMPLATES = ROOT / "templates"


M4_AGENTS = {
    "evolution-orchestrator.md": {
        "inputs": ["schemas/existing-product.schema.json", "schemas/evolution-proposal.schema.json"],
        "outputs": ["READY_FOR_HUMAN_REVIEW", "FAILED_CONTROLLED"],
        "downstream": "Product State Analyst",
    },
    "product-state-analyst.md": {
        "inputs": ["schemas/existing-product.schema.json"],
        "outputs": ["01_NORMALIZED_PRODUCT_CONTEXT.json"],
        "downstream": "Improvement Scout",
    },
    "improvement-scout.md": {
        "inputs": ["01_NORMALIZED_PRODUCT_CONTEXT.json"],
        "outputs": ["02_IMPROVEMENT_OPPORTUNITIES.json", "schemas/evolution-proposal.schema.json"],
        "downstream": "Prioritizer",
    },
    "prioritizer.md": {
        "inputs": ["02_IMPROVEMENT_OPPORTUNITIES.json", "schemas/evolution-proposal.schema.json"],
        "outputs": ["03_FINAL_EVOLUTION_CANDIDATES.json"],
        "downstream": "Human proposal selection",
    },
    "development-handoff-agent.md": {
        "inputs": ["03_FINAL_EVOLUTION_CANDIDATES.json", "schemas/existing-product-handoff.schema.json"],
        "outputs": ["existing-product-handoff.schema.json"],
        "downstream": "GitHub Issue adapter after human approval",
    },
}

REQUIRED_SECTIONS = [
    "## Responsibility",
    "## Inputs",
    "## Outputs",
    "## Allowed Assumptions",
    "## Prohibited Behavior",
    "## Failure Behavior",
    "## Downstream Consumer",
]

FORBIDDEN_REPOSITORY_BEHAVIOR = [
    "modify target repositories",
    "commit",
    "push",
    "create GitHub implementation Issues",
    "add `agent:ready`",
    "invoke koki-agent-kit internals",
    "change koki-agent-kit policy",
]


def test_every_m4_agent_contract_exists_with_required_sections():
    for filename in M4_AGENTS:
        text = (AGENTS / filename).read_text(encoding="utf-8")

        for section in REQUIRED_SECTIONS:
            assert section in text, f"{filename} missing {section}"


def test_agent_input_and_output_boundaries_match_m4_schemas():
    for filename, expected in M4_AGENTS.items():
        text = (AGENTS / filename).read_text(encoding="utf-8")

        for token in expected["inputs"] + expected["outputs"]:
            assert token in text, f"{filename} missing boundary token {token}"
        assert expected["downstream"] in text


def test_all_m4_agents_forbid_direct_target_repository_mutation():
    for filename in M4_AGENTS:
        text = (AGENTS / filename).read_text(encoding="utf-8")

        for phrase in FORBIDDEN_REPOSITORY_BEHAVIOR:
            assert phrase in text, f"{filename} missing prohibited behavior {phrase}"


def test_product_state_analyst_separates_evidence_from_inference():
    text = (AGENTS / "product-state-analyst.md").read_text(encoding="utf-8")

    assert "supplied evidence" in text
    assert "inference" in text
    assert "must not merge supplied evidence and inference" in text


def test_prioritizer_contract_declares_inspectable_ranking_signals():
    text = (AGENTS / "prioritizer.md").read_text(encoding="utf-8")

    for signal in [
        "user value",
        "problem importance",
        "implementation scope",
        "dependency/risk",
        "evidence strength",
    ]:
        assert signal in text
    assert "opaque ranking criteria" in text


def test_prioritizer_schema_boundary_exposes_inspectable_signals():
    schema = (ROOT / "schemas" / "evolution-proposal.schema.json").read_text(encoding="utf-8")

    assert '"signals"' in schema
    for signal in [
        "user_value",
        "problem_importance",
        "implementation_scope",
        "dependency_risk",
        "evidence_strength",
    ]:
        assert signal in schema


def test_development_handoff_agent_stays_inside_m4_2_shape():
    text = (AGENTS / "development-handoff-agent.md").read_text(encoding="utf-8")

    assert "INPUT_EXISTING_PRODUCT.json" in text
    assert "schemas/existing-product.schema.json" in text
    assert "request_type = existing-project" in text
    assert "must not add `agent:ready`" in text
    assert "must not change koki-agent-kit policy" in text


def test_existing_product_templates_are_json_projections():
    expected_templates = {
        "existing-product-state.md": [
            "01_NORMALIZED_PRODUCT_CONTEXT.json",
            "{{current_capabilities}}",
            "{{supplied_evidence}}",
            "{{inferences}}",
        ],
        "existing-improvement-proposal.md": [
            "schemas/evolution-proposal.schema.json",
            "{{proposal_id}}",
            "{{priority_signal}}",
        ],
        "existing-prioritization-report.md": [
            "03_FINAL_EVOLUTION_CANDIDATES.json",
            "{{ranked_candidates}}",
            "{{ranking_signal_summary}}",
        ],
    }

    for filename, tokens in expected_templates.items():
        text = (TEMPLATES / filename).read_text(encoding="utf-8")

        assert "JSON source of truth:" in text
        assert "Markdown projection" in text
        for token in tokens:
            assert token in text, f"{filename} missing {token}"
