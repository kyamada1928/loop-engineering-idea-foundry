import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.project_bootstrapper import (
    BootstrapperError,
    live_bootstrap_git,
    live_create_github_repository,
    live_github_repository_exists,
    live_write_scaffold,
    run_live_bootstrap,
)


def _write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the operator-only live project bootstrap from an explicitly approved new-project trial artifact."
    )
    parser.add_argument("trial_artifact", help="Path to the approved bootstrap trial JSON artifact.")
    args = parser.parse_args(argv)

    artifact = Path(args.trial_artifact)
    trial = json.loads(artifact.read_text(encoding="utf-8"))

    updated = run_live_bootstrap(
        trial,
        github_repository_exists=live_github_repository_exists,
        create_repository=live_create_github_repository,
        local_path_exists=lambda path: path.exists(),
        write_scaffold=live_write_scaffold,
        bootstrap_git=live_bootstrap_git,
        write_trial=lambda payload: _write_json(artifact, payload),
    )
    print(json.dumps({"current_state": updated["current_state"], "repository_url": updated["m7_3b_attempt"]["repository_url"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BootstrapperError as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        raise SystemExit(2)
