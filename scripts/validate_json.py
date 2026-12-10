#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, SchemaError
from jsonschema.exceptions import ValidationError


def load_json(path_text, label):
    path = Path(path_text)
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise RuntimeError(f"File not found: {label} {path}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {label} {path}: line {exc.lineno}, column {exc.colno}: {exc.msg}")


def format_path(error):
    if not error.absolute_path:
        return "$"
    return "$." + ".".join(str(part) for part in error.absolute_path)


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Validate a JSON document against a JSON Schema.")
    parser.add_argument("--schema", required=True, help="Path to a JSON Schema file")
    parser.add_argument("--document", required=True, help="Path to a JSON document file")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv or sys.argv[1:])
    try:
        schema = load_json(args.schema, "schema")
        document = load_json(args.document, "document")
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(document), key=lambda err: list(err.absolute_path))
    except SchemaError as exc:
        print(f"Schema error: {exc.message}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if errors:
        first = errors[0]
        print(f"Validation error at {format_path(first)}: {first.message}", file=sys.stderr)
        return 1

    print(f"valid: {args.document}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
