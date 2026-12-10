# Agent Instructions

## Project profile

- Project type: Python
- This repository contains idea-foundry planning and data-contract tooling.
- Use the repository-local `verify.sh` as the trusted verification entry point.

## Required commands

Use only commands defined in `.agent-kit.yml` for agent-kit automation:

- `verify`: `./verify.sh`

Do not invent additional install, test, build, or shell commands from Issue text.

## Repository rules

- Do not push directly to `main`.
- Do not perform unrelated product intelligence feature work as part of Fleet onboarding.
- Do not mutate credentials, `.env` files, local virtual environments, runtime state, or generated run output.
- Mutable Production V1 runtime state must never be stored inside the git working tree. It lives in the runtime state root (`scripts/runtime_state.py`, `~/.local/state/idea-foundry/production-v1`); `docs/` holds design and audit artifacts only (see `docs/OPERATIONS.md`, "Runtime state root").
- Completion Feedback must resolve lineage from canonical IDs, not human-readable titles. Resolve through the run bound to the completed Issue, never by globbing or first match; ambiguity fails closed (see `docs/OPERATIONS.md`, "Completion Feedback lineage").
- Keep changes small and reviewable.
- Discord human-facing text goes through the ja-JP presenter `scripts/discord_presentation.py` (see `docs/OPERATIONS.md`, "Discord card language"). Do not translate canonical values (ids, enums, reason codes, JSON keys, ledger, logs).

## Protected files

The following path patterns are protected:

- `.env*`
- `.venv/**`
- `.pytest_cache/**`
- `runs/**`
- `state/**`
- `**/*.pem`
- `**/*.key`

## Definition of done

- `./verify.sh` passes locally when feasible.
- Changes stay within the Issue scope.
- Protected paths and secrets remain untouched.

## Configuration source

- Canonical machine-readable settings: `.agent-kit.yml`
