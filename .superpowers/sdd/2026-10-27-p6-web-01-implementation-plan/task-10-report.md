# Task 10 — Connection, Overview, Diff views

**Date:** 2026-10-28
**Commit:** `feat(web): connection, overview and diff views`

## Delivered

- Added data-backed Connection, Overview, and Diff views and wired them into `app.jsx`.
- Connection shows source/target connection fields, read-only profile options, saved profiles, connection-test status, profile switching, and compare navigation.
- Overview shows comparison counts and data-backed changes, filters by operations present in the comparison and all supported risk levels, and links each change to its diff.
- Diff supports side, inline, and tree modes, previous/next and all-delta navigation, forward SQL, rollback notice, and no-comparison/unknown-ID states.
- Added `overview-data.js` and regression tests for filter options and filtering behavior.
- Rebuilt the committed static bundle. No dependencies changed.

## TDD

- Added a regression test requiring risk filters to list `safe`, `warning`, `dangerous`, `destructive`, and `blocked`, including values absent from the current changes. The initial implementation exposed only values found in the comparison, so the regression failed for absent categories.
- Added `riskFilterValues()` with the supported risk list; the regression then passed. Operation filters continue to expose only unique values present in the comparison, preserving API order.
- The fresh full frontend test run below includes all three filter tests and passed.

## Verification

- `node --test test/*.test.mjs` — 7 passed, 0 failed. Node emitted `MODULE_TYPELESS_PACKAGE_JSON` warnings for ES modules in the existing frontend package; no test failures.
- `npm run build` — passed twice. `static/app.js` SHA-256 was identical after both builds: `BCFE998C1D014D9C655818A4EBA69F68446FACB693D5E5F7481DC377FF353824`.
- `uv run ruff check .` — passed.
- `uv run ruff format --check .` — passed; 330 files already formatted.
- `uv run mypy src/ tests/` — passed; no issues in 330 source files.
- `uv run lint-imports` — passed; all 7 contracts kept.
- `uv run pytest tests/unit/web -q` — 70 passed, 1 snapshot passed.
- `uv run pytest -m "not integration and not benchmark" -q` — 2,776 passed, 160 deselected, 63 snapshots passed.
- `git diff --check` — no whitespace errors; Git printed existing LF-to-CRLF working-copy warnings.

## Browser checks

- With fixture API data, verified Connection test status, Overview operation/risk filters, unknown-delta deep link, no-comparison deep link, and side/inline/tree Diff modes.
- The no-comparison deep link made zero compare or diff calls. Unknown delta displayed the not-found state.
- Compared the three views against the reference in Mocha. Inspected the screens in Latte, but did not complete a direct Latte/reference side-by-side comparison.
- These fixture checks do not establish that a live PostgreSQL comparison works.

## Self-review

- Reviewed route-to-view wiring, action callbacks, profile and comparison empty states, risk/op filter behavior, diff mode navigation, and unknown-ID handling.
- Connection values are read-only display text; styled spans are used instead of misleading labels that imply editable controls.
- An OpenSpace reviewer could not authenticate, so review remained local.
- Lighthouse accessibility score was 93. The Connection display-label issue was corrected. Remaining findings appear in inherited chrome: low-contrast text, missing main landmark, and the Sidebar “changes only” label.

## Concerns and scope

- Live PostgreSQL comparison remains blocked on Windows: Psycopg reports `Psycopg cannot use the 'ProactorEventLoop' to run in async mode.` No successful live comparison is claimed; the real-profile browser-plan step remains unchecked.
- Direct Latte/reference comparison remains unverified. Existing Lighthouse findings above remain outside this task’s view changes.
- The seven unrelated SQL/catalog/test modifications in the checkout were left unstaged and excluded from this commit.
