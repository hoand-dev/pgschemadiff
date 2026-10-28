# Task 9 — Chrome, store, routing, command bar

**Date:** 2026-10-28
**Commit:** `feat(web): app chrome, routing, store and command bar`

## Delivered

- Added reducer-backed frontend state and API actions in `store.js`.
- Added reusable terminal chrome, data-backed sidebar/status bar/header, keyboard command bar, help and apply-confirmation modals.
- Added app shell routing integration, persisted theme toggle, tab counts, titlebar viewport sizing, and global navigation chords.
- Rebuilt `static/app.js`; no dependencies changed.

## Verification

- `npm ci` — passed.
- `npm run build` — passed. Rebuilt bundle SHA-256: `950E09C0737DB38B5076F6B4794A629C55E9B5BD1F38768321BB9787A86647D6` (matches the pre-rebuild bundle).
- `node --test test/store.test.mjs` — 3 passed.
- `uv run pytest tests/unit/web -q` — 70 passed, 1 snapshot passed.
- `uv run ruff check .` — passed.
- `uv run ruff format --check .` — passed; 330 files already formatted.
- `uv run mypy src/ tests/` — passed; no issues in 330 source files.
- `uv run lint-imports` — passed; all 7 contracts kept.
- `git diff --check` — no whitespace errors (Git printed existing LF-to-CRLF warnings).

## Browser smoke checks

Passed: all seven `g` view chords; `gT` theme toggle and persistence; `?` opens help and Escape closes it; Back/Forward navigation; reload restores `/diff/d0001?mode=tree`; no browser-console errors.

The `:diff <name>` command was exercised, but no matching change was available to verify successful diff navigation. Live comparison was blocked: one profile uses unsupported filters; another hits a Windows Psycopg async-loop error. The supplied server log reports `Psycopg cannot use the 'ProactorEventLoop' to run in async mode`. This backend/runtime issue is outside Task 9's frontend scope; successful `:diff` navigation remains unverified until a comparison can load.

## Scope protection

Only Task 9 frontend files, generated bundle, plan checkboxes, and this report are included. Seven unrelated SQL/catalog/test changes remain untouched and unstaged.
