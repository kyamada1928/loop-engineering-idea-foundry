# M3 One-Theme Pilot

## Run

- Run ID: `m3-pilot-2026-08-03-001`
- Stage: `pilot`
- Theme ID: `familiar-consumer-friction`
- Theme selection reason: first fixed pilot theme
- Adapter: `CodexCliAgentAdapter`
- Elapsed time: approximately 1 minute
- Human intervention count: 0
- Readiness recommendation: `EXECUTION_BLOCKED`

## Outcome

The pilot attempted the live Codex CLI boundary and stopped before usable generation. Heretic, Cross-domain, Human Behavior, and Device Capability each failed after 1 retry with output count 0. Cliche Detector and Productizer were not reached because upstream live ideation was blocked. Baseline generation produced no usable output.

Committed artifacts:

- `docs/m3-evaluation/m3-pilot-2026-08-03-001-comparison.json`
- `docs/m3-evaluation/m3-pilot-2026-08-03-001-summary.md`

The comparison record parses as JSON. Trusted schema validation is provided by the repository-declared agent-kit path: `.agent-kit.yml` requires a worktree-local Python venv and tracked `requirements-dev.txt`, and `./verify.sh` requires `jsonschema` and `pytest` before running tests and schema checks. Manual local pilot execution can lack those dependencies, but that does not change the trusted verification contract.

Follow-up diagnosis classified the common failure as `ENVIRONMENT_BINDING_FAILURE`: the Codex CLI binary was present and version reporting worked, but `codex exec` failed before authentication checks, prompt generation, or output parsing while initializing the in-process app-server/PATH-alias runtime in the managed environment. Sanitized stderr was `failed to initialize in-process app-server client: Operation not permitted (os error 1)`. Retrying did not recover because baseline and all live ideation agents reused that same common adapter path.

The adapter fix keeps ChatGPT/Codex CLI authentication and does not introduce API-key execution. It uses fixed argv with `shell=False`, repository worktree cwd, `--cd <worktree>`, `--skip-git-repo-check`, stdin prompt transfer with `-`, `--output-last-message` parsing, timeout handling, sanitized failure categories, and fail-closed behavior for malformed output. This historical run remains blocked; the next pilot must use a distinct new run ID. Human quality judgments remain pending and were not fabricated. The full three-theme evaluation and final M3 Go / No-Go decision remain unperformed.
