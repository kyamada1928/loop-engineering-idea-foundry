import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
SMOKE_FIXTURE = ROOT / "tests" / "fixtures" / "new-product-smoke"

EXPECTED_TEMPLATES = [
    "brief.md",
    "raw-ideas.md",
    "idea-graveyard.md",
    "reusable-parts.md",
    "cliche-review.md",
    "productized-ideas.md",
    "final-report.md",
]


def test_new_product_templates_exist_and_declare_json_source_of_truth():
    for template_name in EXPECTED_TEMPLATES:
        template = TEMPLATES / template_name
        assert template.exists(), f"missing template: {template_name}"
        text = template.read_text(encoding="utf-8")
        assert "JSON source of truth" in text
        assert "{{" in text and "}}" in text, f"{template_name} is not parameterized"


def test_smoke_brief_fixture_is_reproducible_and_blocks_generic_apps():
    brief = json.loads((SMOKE_FIXTURE / "brief.json").read_text(encoding="utf-8"))

    assert brief["id"] == "new-product-smoke-m1b"
    assert brief["theme"] == "20-30s professionals: make ordinary daily life slightly extraordinary and adventurous through an iPhone experience"
    assert brief["output"]["ideas_per_agent"] == 12
    assert brief["output"]["schema"] == "schemas/idea.schema.json"
    assert brief["independence_rules"]["forbidden_for_ideation_agents"] == [
        "other ideation agent outputs",
        "past-products",
        "cliche detector evaluations",
        "first 30 exclusion rule",
    ]
    assert {
        "generic AI chat app",
        "generic HABIT",
        "generic habit tracker",
        "AI add-on to an existing app",
    }.issubset(set(brief["constraints"]["forbidden_patterns"]))
