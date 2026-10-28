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

## Fix round 1 (base `3dca58a`)

### Review fixes

- Clarified in this guide and `docs/ui-design.md` that `:apply` only navigates; applying requires a saved bundle, separate dry-run/apply actions, confirmation, explicit destructive approval where needed, and is refused for BLOCKED bundles.
- Marked P6-WEB-01 incomplete until the real-database seven-view Mocha/Latte verification is complete; implementation-delivered caveat retained.
- Added row counts to the hidden-panel contract, documented `/` -> `/overview`, `--config PATH`, and default `--port 0`, and corrected README wording.
- Kept `REVIEW.md` unchanged: Step 2 remains unverified due to Windows Psycopg `ProactorEventLoop`; no workaround or live success claim.

### Fresh verification tails (rerun)

- `uv run ruff check .` (exit 0): `All checks passed!`
- `uv run ruff format --check .` (exit 0): `331 files already formatted`
- `uv run mypy src/ tests/` (exit 0): `Success: no issues found in 331 source files`
- `uv run lint-imports` (exit 0): `Contracts: 7 kept, 0 broken.`
- `uv run pytest -m "not integration and not benchmark" -q` (exit 0): `63 snapshots passed.`; `2776 passed, 161 deselected in 138.22s (0:02:18)`.
- `uv run pytest tests/integration --collect-only -q` (exit 0): `159 tests collected in 1.07s`.
- `npm ci` in `src/presentation/web/frontend` (exit 0): `added 7 packages`; audit reported one moderate vulnerability.
- `npm test` in `src/presentation/web/frontend` (exit 0): `# tests 9`, `# pass 9`, `# fail 0`.
- `npm run build` in `src/presentation/web/frontend` (exit 0): `> node build.mjs`.
- From repository root, after that build, `git diff --exit-code -- src/presentation/web/static` (exit 0): no generated static changes; bundle is fresh.
- `uv build -o C:\Users\hoandev\AppData\Local\Temp\opencode\p6-web-01-dist` (exit 0), actual output tail:
  ```text
  Building source distribution...
  Building wheel from source distribution...
  Successfully built C:\Users\hoandev\AppData\Local\Temp\opencode\p6-web-01-dist\pgschemadiff-0.1.0.tar.gz
  Successfully built C:\Users\hoandev\AppData\Local\Temp\opencode\p6-web-01-dist\pgschemadiff-0.1.0-py3-none-any.whl
  ```
- `uv run python scripts/check_dist.py C:\Users\hoandev\AppData\Local\Temp\opencode\p6-web-01-dist` (exit 0): `Distribution check passed: 1 wheel(s), 1 sdist(s)`.

### Focused documentation checks

Confirmed apply instructions, hidden row counts, root redirect, `--config PATH`, `--port 0`, corrected README text, and unchecked P6-WEB-01 status. `git diff --check` clean for Task 13 paths. Visual Step 2 remains pending.

## Fix round 2 (base `0d52ee9`)

- Replaced invalid `#10-screens` link with `#10-implementation-tasks-phase-4`, matching the actual `## 10. Implementation tasks (Phase 4)` heading.
- Added the controller-provided `uv build` output tail verbatim above. Preserved the `scripts/check_dist.py` pass evidence.
- No gates rerun; no visual verification performed or claimed.
