from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_verify_script_does_not_shell_out_to_git():
    script = (ROOT / "verify.sh").read_text(encoding="utf-8")

    assert "git " not in script
