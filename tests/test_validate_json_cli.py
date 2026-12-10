import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "validate_json.py"


def run_cli(*args, cwd=None):
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=cwd or ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def test_cli_valid_document_returns_zero():
    result = run_cli(
        "--schema",
        "schemas/idea.schema.json",
        "--document",
        "schemas/examples/idea.valid.json",
    )
    assert result.returncode == 0
    assert "valid" in result.stdout


def test_cli_invalid_document_returns_nonzero_and_path():
    result = run_cli(
        "--schema",
        "schemas/idea.schema.json",
        "--document",
        "schemas/examples/idea.invalid-id.json",
    )
    assert result.returncode != 0
    assert "Validation error" in result.stderr
    assert "id" in result.stderr


def test_cli_missing_file_returns_nonzero():
    result = run_cli(
        "--schema",
        "schemas/idea.schema.json",
        "--document",
        "schemas/examples/missing.json",
    )
    assert result.returncode != 0
    assert "File not found" in result.stderr


def test_cli_works_from_other_current_directory():
    result = run_cli(
        "--schema",
        str(ROOT / "schemas" / "idea.schema.json"),
        "--document",
        str(ROOT / "schemas" / "examples" / "idea.valid.json"),
        cwd=ROOT / "docs",
    )
    assert result.returncode == 0
