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

## Review fix — tree row navigation (round 1)

**Finding:** aggregate schema/group rows carry descendant `delta_ids`; the App selection callback navigated on any first ID. The callback now navigates only when the selected node has no children and has a delta ID. Changed leaf object navigation remains intact.

**Initial Task 9 TDD evidence:** the prior session records RED from the missing `store.js`, a corrected test identity assertion, then GREEN with 3/3 store tests. Its original terminal transcript was not retained; no verbatim output is claimed here.

**Regression check:** `node --test test/tree-navigation.test.mjs`

RED, before the guard (expected failure):

```text
TAP version 13
# Subtest: aggregate schema and group rows do not navigate; changed leaf rows do
not ok 1 - aggregate schema and group rows do not navigate; changed leaf rows do
  ---
  duration_ms: 2.2616
  type: 'test'
  location: 'D:\\repositories\\pgschemadiff\\src\\presentation\\web\\frontend\\test\\tree-navigation.test.mjs:10:1'
  failureType: 'testCodeFailure'
  error: |-
    Expected values to be strictly deep-equal:
    + actual - expected
    + [
    +   [
    +     'diff',
    +     'd-schema'
    +   ],
    +   [
    +     'diff',
    +     'd-group'
    +   ]
    + ]
    - []
  code: 'ERR_ASSERTION'
  name: 'AssertionError'
  expected: []
  actual:
    0:
      0: 'diff'
      1: 'd-schema'
    1:
      0: 'diff'
      1: 'd-group'
  operator: 'deepStrictEqual'
  stack: |-
    TestContext.<anonymous> (file:///D:/repositories/pgschemadiff/src/presentation/web/frontend/test/tree-navigation.test.mjs:16:10)
    Test.runInAsyncScope (node:async_hooks:214:14)
    Test.run (node:internal/test_runner/test:1047:25)
    Test.start (node:internal/test_runner/test:944:17)
    startSubtestAfterBootstrap (node:internal/test_runner/harness:296:17)
  ...
1..1
# tests 1
# suites 0
# pass 0
# fail 1
# cancelled 0
# skipped 0
# todo 0
# duration_ms 77.9291
Exited with code 1
```

GREEN, after the guard:

```text
TAP version 13
# Subtest: aggregate schema and group rows do not navigate; changed leaf rows do
ok 1 - aggregate schema and group rows do not navigate; changed leaf rows do
  ---
  duration_ms: 1.3286
  type: 'test'
  ...
1..1
# tests 1
# suites 0
# pass 1
# fail 0
# cancelled 0
# skipped 0
# todo 0
# duration_ms 78.8079
```

**Browser check:** with a stubbed comparison fixture, clicking `public` and `tables` collapsed/expanded their rows while URL stayed `/overview`; clicking leaf `users` navigated to `/diff/d0001`.

**Post-fix verification:** `npm run build` passed; `node --test test/*.test.mjs` passed all 4 tests. The browser check used a stubbed API fixture because live PostgreSQL remains blocked by the Windows Psycopg ProactorEventLoop issue above. No new dependencies.
