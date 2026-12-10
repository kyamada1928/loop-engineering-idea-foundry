import json
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "m3-live-agent-evaluation" / "themes.json"
SCHEMA = ROOT / "schemas" / "m3-evaluation-run.schema.json"
TEMPLATE = ROOT / "templates" / "m3-evaluation-run.md"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validator():
    schema = load_json(SCHEMA)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def valid_record():
    return {
        "run_id": "m3-final-2026-08-02-001",
        "evaluation_stage": "final",
        "themes": [
            {
                "theme_id": "familiar-consumer-friction",
                "comparison": {
                    "baseline": {"source_type": "baseline", "recording_path": "local-only/runs/baseline.json", "idea_count": 6},
                    "multi_agent": {"source_type": "multi_agent", "recording_path": "local-only/runs/final_3.json", "idea_count": 3},
                },
                "scores": {
                    "novelty": {"baseline": 3, "multi_agent": 6, "evidence": ["baseline reused habit tracking", "multi-agent used receipt timing"]},
                    "surprise": {"baseline": 2, "multi_agent": 6, "evidence": ["baseline was predictable", "multi-agent included a non-obvious trigger"]},
                    "build_interest": {"baseline": 4, "multi_agent": 7, "evidence": ["prototype path was clearer in final ideas"]},
                    "usefulness": {"baseline": 5, "multi_agent": 6, "evidence": ["target moment was concrete"]},
                    "agent_diversity": {"baseline": 1, "multi_agent": 7, "evidence": ["four ideation agents produced distinct mechanisms"]},
                    "duplication_cliche_rate": {"baseline": 6, "multi_agent": 3, "evidence": ["dedupe log and Cliche Review summary"]},
                    "schema_validity": {"baseline": 10, "multi_agent": 10, "evidence": ["schema validator passed"]},
                    "execution_stability": {"baseline": 8, "multi_agent": 8, "evidence": ["no unrecovered step failures"]},
                    "codex_usage": {"baseline": 9, "multi_agent": 6, "evidence": ["recorded CLI turns and elapsed time"]},
                    "human_intervention_count": {"baseline": 10, "multi_agent": 8, "evidence": ["operator log counted interventions"]},
                },
                "winner": "multi_agent",
                "prototype_candidate_ids": ["IDEA-2026-001"],
                "human_judgment_notes": ["Multi-agent result had one testable concept worth prototyping."],
                "automated_measure_notes": ["Schema validity, duplicate rate, run IDs, and usage counts came from recorded artifacts."],
            },
            {
                "theme_id": "physical-device-capability",
                "comparison": {
                    "baseline": {"source_type": "baseline", "recording_path": "local-only/runs/baseline.json", "idea_count": 6},
                    "multi_agent": {"source_type": "multi_agent", "recording_path": "local-only/runs/final_3.json", "idea_count": 3},
                },
                "scores": {
                    axis: {"baseline": 5, "multi_agent": 5, "evidence": ["recorded evidence"]}
                    for axis in [
                        "novelty",
                        "surprise",
                        "build_interest",
                        "usefulness",
                        "agent_diversity",
                        "duplication_cliche_rate",
                        "schema_validity",
                        "execution_stability",
                        "codex_usage",
                        "human_intervention_count",
                    ]
                },
                "winner": "tie",
                "prototype_candidate_ids": [],
                "human_judgment_notes": ["No clear winner."],
                "automated_measure_notes": ["Automated measures were retained."],
            },
            {
                "theme_id": "awkward-social-behavior",
                "comparison": {
                    "baseline": {"source_type": "baseline", "recording_path": "local-only/runs/baseline.json", "idea_count": 6},
                    "multi_agent": {"source_type": "multi_agent", "recording_path": "local-only/runs/final_3.json", "idea_count": 3},
                },
                "scores": {
                    axis: {"baseline": 4, "multi_agent": 7, "evidence": ["recorded evidence"]}
                    for axis in [
                        "novelty",
                        "surprise",
                        "build_interest",
                        "usefulness",
                        "agent_diversity",
                        "duplication_cliche_rate",
                        "schema_validity",
                        "execution_stability",
                        "codex_usage",
                        "human_intervention_count",
                    ]
                },
                "winner": "multi_agent",
                "prototype_candidate_ids": [],
                "human_judgment_notes": ["Multi-agent result was more surprising."],
                "automated_measure_notes": ["All measurements were traceable."],
            },
        ],
        "go_no_go": {
            "multi_agent_theme_wins": 2,
            "prototype_candidate_count": 1,
            "cost_acceptable": True,
            "stability_acceptable": True,
            "decision": "GO",
            "reason": "Multi-agent won 2 of 3 themes, produced one prototype candidate, and met cost and stability thresholds.",
        },
    }


def schema_errors(record):
    return list(validator().iter_errors(record))


def test_m3_theme_fixture_defines_three_distinct_fixed_inputs():
    fixture = load_json(FIXTURE)

    assert [theme["theme_id"] for theme in fixture["themes"]] == [
        "familiar-consumer-friction",
        "physical-device-capability",
        "awkward-social-behavior",
    ]
    assert len({theme["theme_id"] for theme in fixture["themes"]}) == 3
    assert all(theme["selection_reason"] for theme in fixture["themes"])
    assert all(theme["normal_prompt_baseline"] for theme in fixture["themes"])
    assert all("must not prescribe" not in theme["theme"].lower() for theme in fixture["themes"])


def test_m3_template_declares_recording_formats_and_execution_order():
    text = TEMPLATE.read_text(encoding="utf-8")

    for phrase in [
        "theme input",
        "normal prompt baseline",
        "independent live ideation agents",
        "First 30 exclusion",
        "Cliche Review",
        "Productizer",
        "Final 3",
        "Baseline output record",
        "Multi-agent output record",
        "Scoring comparison record",
        "Go / No-Go report",
    ]:
        assert phrase in text


def test_m3_evaluation_record_validates_scoring_contract():
    assert schema_errors(valid_record()) == []


def test_m3_pilot_record_validates_with_one_fixed_theme():
    record = valid_record()
    record["run_id"] = "m3-pilot-2026-08-02-001"
    record["evaluation_stage"] = "pilot"
    record["themes"] = [record["themes"][0]]
    record["go_no_go"] = {
        "multi_agent_theme_wins": 0,
        "prototype_candidate_count": 1,
        "cost_acceptable": True,
        "stability_acceptable": True,
        "decision": "NO-GO",
        "reason": "Pilot records one fixed theme only; it documents readiness but does not decide the final M3 Go / No-Go.",
    }

    assert schema_errors(record) == []


def test_m3_final_record_still_requires_all_three_fixed_themes():
    record = valid_record()
    record["evaluation_stage"] = "final"
    record["run_id"] = "m3-final-2026-08-02-001"
    record["themes"] = [record["themes"][0]]

    assert schema_errors(record)


def test_m3_evaluation_rejects_out_of_range_scores():
    record = valid_record()
    record["themes"][0]["scores"]["novelty"]["multi_agent"] = 11

    assert schema_errors(record)


def test_m3_evaluation_requires_evidence_for_each_score():
    record = valid_record()
    record["themes"][0]["scores"]["novelty"]["evidence"] = []

    assert schema_errors(record)


def test_m3_evaluation_distinguishes_baseline_from_multi_agent_records():
    record = valid_record()
    record["themes"][0]["comparison"]["multi_agent"] = deepcopy(record["themes"][0]["comparison"]["baseline"])

    assert schema_errors(record)


def test_m3_evaluation_rejects_duplicate_theme_ids():
    record = valid_record()
    record["themes"][1]["theme_id"] = record["themes"][0]["theme_id"]

    assert schema_errors(record)


def test_m3_evaluation_rejects_malformed_go_no_go_calculation():
    record = valid_record()
    record["go_no_go"]["decision"] = "GO"
    record["go_no_go"]["multi_agent_theme_wins"] = 1

    assert schema_errors(record)


def test_committed_m3_pilot_comparison_record_validates():
    record = load_json(ROOT / "docs" / "m3-evaluation" / "m3-pilot-2026-08-03-001-comparison.json")

    assert schema_errors(record) == []
    assert record["evaluation_stage"] == "pilot"
    assert [theme["theme_id"] for theme in record["themes"]] == ["familiar-consumer-friction"]
    assert "full three-theme" in record["go_no_go"]["reason"]


def test_committed_m3_pilot_007_comparison_record_validates():
    record = load_json(ROOT / "docs" / "m3-evaluation" / "m3-pilot-2026-08-03-007-comparison.json")

    assert schema_errors(record) == []
    assert record["run_id"] == "m3-pilot-2026-08-03-007"
    assert record["evaluation_stage"] == "pilot"
    assert [theme["theme_id"] for theme in record["themes"]] == ["familiar-consumer-friction"]
    assert "final full three-theme" in record["go_no_go"]["reason"]
