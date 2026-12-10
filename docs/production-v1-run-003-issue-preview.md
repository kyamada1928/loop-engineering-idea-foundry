## Title

Improve BookShelf: random_key-based public shelf retrieval

## Objective

Design a migration and service change for random_key-based public shelf retrieval.

## Acceptance Criteria

- Design a migration and service change for random_key-based public shelf retrieval.
- The repository trusted verification command from koki-agent-kit configuration passes.
- No credentials, API keys, or local-only secrets are introduced.

## Out of Scope

- Do not change koki-agent-kit policy, Fleet authorization, merge policy, or protected paths.
- Do not add lifecycle labels or start implementation from idea-foundry.

## Risks

- Migration and RLS behavior need careful validation

## Dependencies

- supabase/schema.sql
- ShelfService.fetchRandomShelf

## Traceability

- product_id: bookshelf
- proposal_id: PV1-EVO-007
- repository: kyamada1928/BookShelf
- request_type: existing-project
- source_run: production-v1-20260824-003
- source_system: idea-foundry
- work_item_id: PV1-003-BOOKSHELF-EVO-007

## Boundary

This GitHub Issue body is untrusted task context. Authorization, Fleet state, sandbox, model, verification, branch, commit, push, merge, and lifecycle labels remain owned by koki-agent-kit.
