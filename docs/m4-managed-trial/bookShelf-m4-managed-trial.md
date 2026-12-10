# M4-4 BookShelf Managed Repository Trial

Classification: `M4_MANAGED_TRIAL_PASS`

BookShelf (`kyamada1928/BookShelf`) was used as read-only product context. The trial converted observed repository evidence into a schema-shaped Existing Product input, produced four ranked evolution proposals through the existing M4 boundaries, and validated an `existing-project` handoff dry run for the highest-ranked proposal.

Structured source of truth: `docs/m4-managed-trial/bookShelf-m4-managed-trial.json`

## Evidence

- `README.md`
- `implementation_summary.md`
- `Package.swift`
- `supabase/schema.sql`
- `TonariNoHondana/Services/ShelfService.swift`
- `TonariNoHondana/Services/BookSearchService.swift`

## Unsupported Fields

- Target users are not explicitly identified in repository evidence.
- Direct user feedback is not present; no user feedback was fabricated.

## Ranked Candidates

1. `EVO-001`: existing shelf editing screen is not implemented.
2. `EVO-002`: openBD ISBN enrichment is not implemented.
3. `EVO-003`: random shelf retrieval is MVP-oriented and not efficient for larger datasets.
4. `EVO-004`: admin report review screen is planned but not implemented.

## Handoff Dry Run

- `request_type`: `existing-project`
- `source_system`: `idea-foundry`
- Repository: `kyamada1928/BookShelf`
- GitHub Issue created: NO
- `agent:ready` added: NO
- Target repository modified: NO
