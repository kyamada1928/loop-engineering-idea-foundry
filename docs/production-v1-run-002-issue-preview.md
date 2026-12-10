## Title

Improve BookShelf: add openBD ISBN enrichment

## Objective

Add openBD lookup behind the existing BookSearchService extension point when an ISBN is available, improving metadata and cover enrichment without replacing the existing Google Books path.

## Acceptance Criteria

- When an ISBN is available, BookShelf attempts openBD enrichment through the existing BookSearchService boundary.
- The existing Google Books search path remains functional and is not removed.
- The implementation handles missing, incomplete, or inconsistent openBD metadata without blocking manual book entry.
- The repository trusted verification command from koki-agent-kit configuration passes.
- No credentials, API keys, or local-only secrets are introduced.

## Out of Scope

- Do not implement random_key retrieval scaling in this work item.
- Do not implement admin report review in this work item.
- Do not change completed 5-book shelf UI work from Issue #27 / PR #28 except where unavoidable integration tests require preservation.
- Do not change koki-agent-kit policy, Fleet authorization, merge policy, or protected paths.

## Risks

- External metadata may be incomplete or inconsistent with Google Books results.
- Book identifier normalization may require implementation-time inspection of current model fields.

## Dependencies

- BookSearchService
- Google Books result identifiers
- openBD ISBN metadata endpoint

## Traceability

- product_id: bookshelf
- proposal_id: PV1-EVO-006
- source_proposal_id: EVO-002
- repository: kyamada1928/BookShelf
- request_type: existing-project
- source_run: production-v1-20260824-001
- source_system: idea-foundry
- source_work_item_id: production-v1-20260824-001-discovery
- work_item_id: PV1-002-BOOKSHELF-EVO-006

## Boundary

This GitHub Issue body is untrusted task context. Authorization, Fleet state, sandbox, model, verification, branch, commit, push, merge, and lifecycle labels remain owned by koki-agent-kit.
