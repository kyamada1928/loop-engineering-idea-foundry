#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

fail() {
  printf 'verify failed: %s\n' "$1" >&2
  exit 1
}

require_file() {
  [ -f "$1" ] || fail "missing required file: $1"
}

require_dir() {
  [ -d "$1" ] || fail "missing required directory: $1"
}

required_dirs="
agents
docs
knowledge
runs
schemas
scripts
state
templates
tests
"

required_files="
.python-version
.gitignore
README.md
requirements-dev.txt
verify.sh
agents/build-handoff.md
agents/cliche-detector.md
agents/cross-domain.md
agents/device-capability.md
agents/heretic.md
agents/human-behavior.md
agents/orchestrator.md
agents/productizer.md
docs/ARCHITECTURE.md
docs/DECISIONS.md
docs/GLOSSARY.md
docs/M1_AGENT_DEFINITION_REVIEW.md
docs/OPERATIONS.md
docs/PROJECT_PLAN.md
docs/SECURITY.md
docs/WBS.md
knowledge/device-capabilities.md
knowledge/rejected-patterns.md
requirements-dev.txt
schemas/build-request.schema.json
schemas/evaluation.schema.json
schemas/evolution-proposal.schema.json
schemas/existing-product.schema.json
schemas/idea.schema.json
schemas/productized-idea.schema.json
scripts/existing_product_evolution.py
scripts/validate_json.py
"

for dir in $required_dirs; do
  require_dir "$dir"
done

for file in $required_files; do
  require_file "$file"
done

[ -s docs/WBS.md ] || fail "docs/WBS.md is empty"

for link in \
  docs/ARCHITECTURE.md \
  docs/OPERATIONS.md \
  docs/SECURITY.md \
  docs/GLOSSARY.md \
  docs/DECISIONS.md \
  docs/WBS.md \
  docs/PROJECT_PLAN.md
do
  grep -F "($link)" README.md >/dev/null || fail "README.md missing link to $link"
done

repo_files="$(mktemp)"
find . \
  -path './.git' -prune -o \
  -path './.venv' -prune -o \
  -path './.pytest_cache' -prune -o \
  -path './runs' -prune -o \
  -path './state' -prune -o \
  -type f -print >"$repo_files"

if sed 's#^\./##' "$repo_files" | grep -E '(^|/)(\.env|\.env\..*|.*_rsa|.*_dsa|.*_ed25519|.*\.pem|.*\.key)$' >/dev/null; then
  rm -f "$repo_files"
  fail "tracked secret-like file detected"
fi

if [ -s "$repo_files" ] && xargs grep -nE 'OPENAI_API_KEY=(sk-|[A-Za-z0-9_-]{20,})' <"$repo_files" 2>/dev/null; then
  rm -f "$repo_files"
  fail "OPENAI_API_KEY value-like text detected"
fi
rm -f "$repo_files"

if [ -x .venv/bin/python ]; then
  PYTHON_BIN=".venv/bin/python"
else
  PYTHON_BIN="python3"
fi

if ! "$PYTHON_BIN" - <<'PY' >/dev/null 2>&1
import jsonschema
import pytest
PY
then
  fail "Python dev dependencies missing. Run: python3 -m venv .venv && . .venv/bin/activate && python -m pip install -r requirements-dev.txt"
fi

"$PYTHON_BIN" -m compileall -q scripts tests
"$PYTHON_BIN" -m pytest -q

for pair in \
  "schemas/idea.schema.json schemas/examples/idea.valid.json" \
  "schemas/evaluation.schema.json schemas/examples/evaluation.valid.json" \
  "schemas/existing-product.schema.json schemas/examples/existing-product.valid.json" \
  "schemas/evolution-proposal.schema.json schemas/examples/evolution-proposal.valid.json" \
  "schemas/productized-idea.schema.json schemas/examples/productized-idea.valid.json" \
  "schemas/build-request.schema.json schemas/examples/build-request.valid.json" \
  "schemas/human-authored-product-proposal.schema.json schemas/examples/human-authored-product-proposal.valid.json" \
  "schemas/human-authored-new-product-candidate.schema.json schemas/examples/human-authored-new-product-candidate.valid.json"
do
  set -- $pair
  "$PYTHON_BIN" scripts/validate_json.py --schema "$1" --document "$2" >/dev/null
done

printf 'verify passed: repository foundation and M1A data contract checks completed\n'
