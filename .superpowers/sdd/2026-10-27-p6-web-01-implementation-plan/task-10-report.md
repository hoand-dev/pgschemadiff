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

## Follow-up refinement — Diff navigation buttons

- Applied one scoped `.diff-nav-button` style to previous/next, regular delta-ID jumps, and unknown-delta choices. Active delta uses existing `aria-current="page"`; labels and click handlers remain unchanged. Global `.chip` tags remain untouched.
- Fixture browser checks: at 1440×900, inspected Mocha and Latte; at 500×844, inspected both themes. Chrome DevTools capped the requested 390px width at 500px. Active delta stayed emphasized; hover used surface tokens, keyboard focus showed a 2px lavender outline, and previous/next disabled correctly at first/last delta. Clicked next, previous, and an unknown-ID choice; routes updated to the expected deltas.
- Narrow-view concern: the app shell is wider than the 500px viewport (`.terminal` scroll width 787px), so the main pane requires horizontal scrolling. Left existing shell layout unchanged; navigation row itself fits in the pane.
- Impeccable `detect --json` ran once on `diff.jsx` and `theme.css`; exited 1 with two warnings outside the changed rules: existing `.progress` `transition: width` at `theme.css:594` and `.note` side-tab border at `theme.css:837`. Left both unrelated styles untouched.
- Fresh `npm run build` passed; `node --test test/*.test.mjs` passed 7/7. `git diff --check` reported no whitespace errors (Git emitted existing LF-to-CRLF working-copy warnings).
- Live PostgreSQL remains unverified due to the recorded Windows Psycopg `ProactorEventLoop` issue; checks used fixture API data. Seven unrelated SQL/catalog/test files remain unstaged and excluded from the refinement commit.

## Review finding fix — null side-by-side values

- Fixed the Important review finding: a `null` row value now renders as `label: absent` instead of a dangling `label:`.
- Added a real React server-render regression test. TDD RED showed `comment:`; after the fix, `npm test` passed 8/8. Node emitted existing `MODULE_TYPELESS_PACKAGE_JSON` warnings for frontend ES modules.
- `npm run build` passed and regenerated the static bundle. No new dependencies.
- The prior review's Minor clickable-table-row semantics concern remains outside this fix. Live PostgreSQL and direct Latte/reference verification limitations above remain unchanged.
