import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.fleet_ready_repair import RepairBlocked, run_fleet_ready_repair


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the operator-only Fleet-ready repair for the existing M7 trial repository."
    )
    parser.add_argument("repair_plan", help="Path to the prepared M7-3c Fleet-ready repair plan JSON.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate preflight and print planned mutations without modifying the consumer repository.",
    )
    args = parser.parse_args(argv)
    plan = json.loads(Path(args.repair_plan).read_text(encoding="utf-8"))
    result = run_fleet_ready_repair(plan, execute=not args.dry_run, push=not args.dry_run)
    payload = {"result": result["result"]}
    if args.dry_run:
        payload["planned_mutations"] = result.get("planned_mutations")
        payload["repair_branch"] = result.get("repair_branch")
    print(json.dumps(payload, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RepairBlocked as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        raise SystemExit(2)
