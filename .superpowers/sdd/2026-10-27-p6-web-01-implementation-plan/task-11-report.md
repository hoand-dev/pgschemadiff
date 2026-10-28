# Task 11 report — Migration, Apply, History, Settings

## Delivered

- Added real-data Migration, Apply, History, and Settings views and wired them through `App` to existing store actions/API state.
- Apply view replays fresh `EventSource` streams on `/apply/<run_id>` reload, while the store prevents a second stream after normal run creation; event receive timestamps and terminal `done` payloads drive the log/progress.
- Retained confirmation gating for real apply. Dry run and cancellation use existing API actions. No mock data or unsupported capability panels added.
- Rebuilt committed `src/presentation/web/static/app.js`. Frontend dependency pins unchanged.

## Evidence

- `npm test`: 9 passed, 0 failed. Node emitted existing `MODULE_TYPELESS_PACKAGE_JSON` warnings.
- `npm run build`: passed.
- `uv run ruff check .`: passed.
- `uv run ruff format --check .`: passed (330 files).
- `uv run mypy src/ tests/`: passed (330 source files).
- `uv run lint-imports`: 7 contracts kept, 0 broken.
- `uv run pytest tests/unit/web -q`: 70 passed, 1 snapshot passed.
- `git diff --check`: passed; only line-ending conversion warnings for workspace files.

## Limitations

- Step 2 remains unchecked: no live browser/real-local-PostgreSQL workflow was verified. Known Windows Psycopg `ProactorEventLoop` limitation prevents claiming that flow; fixture-backed browser verification was not available in this run.
- Build and tests confirm frontend compilation/store behavior, not live migration/apply behavior or Mocha/Latte visual parity.
- Preserved all seven unrelated SQL emitter/catalog/test edits; they are excluded from this task commit.
