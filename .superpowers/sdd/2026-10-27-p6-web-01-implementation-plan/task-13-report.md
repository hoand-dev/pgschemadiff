# Task 13 report - docs, tracking, visual check, full gate

## Delivered

- Added Web adapter contract/URL/security section to `docs/ui-design.md`, README launch guidance, and `docs/guide/web.md` with install, token URL, `--port`, `--no-open`, and frontend rebuild instructions.
- Added P6-WEB-01 Phase 6 tracking, updated spec status, and checked Task 13 Steps 1, 3, and 4 only.
- Step 2 remains unchecked. Real PostgreSQL/browser check and complete Mocha/Latte comparison remain unverified. Windows Psycopg `ProactorEventLoop` limitation documented in `REVIEW.md` and prior Task 10/11 reports; no bypass or success claim.

## Gate results

- `uv run ruff check .` - passed.
- `uv run ruff format --check .` - passed, 331 files formatted.
- `uv run mypy src/ tests/` - passed, 331 source files.
- `uv run lint-imports` - passed, 7 contracts kept.
- `uv run pytest -m "not integration and not benchmark" -q` - 2,776 passed, 161 deselected, 63 snapshots passed.
- `uv run pytest tests/integration --collect-only -q` - passed, 159 tests collected.
- In `src/presentation/web/frontend`: `npm ci` - passed; `npm test` - 9 passed; `npm run build` - passed; `git diff --exit-code -- src/presentation/web/static` - passed (generated bundle unchanged).
- `uv build -o C:\Users\hoandev\AppData\Local\Temp\opencode\p6-web-01-dist` - passed; `uv run python scripts/check_dist.py C:\Users\hoandev\AppData\Local\Temp\opencode\p6-web-01-dist` - passed (wheel and sdist).
- npm ci reported one moderate audit vulnerability; existing Node ES-module warnings remain.
