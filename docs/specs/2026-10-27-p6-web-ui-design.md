# P6-WEB-01 — Local web UI (`pgsd web`) design

**Status:** Approved; implementation delivered. Live PostgreSQL visual verification and direct Mocha/Latte reference comparison remain pending (see `REVIEW.md`).
**Date:** 2026-10-27
**Task:** new `docs/TASKS.md` row P6-WEB-01 "Local web UI matching the reference design"
**Plan:** `docs/plans/2026-10-27-p6-web-01-implementation-plan.md` (to be written after spec approval)
**Visual reference:** `docs/ui-design/reference/` (React prototype) and `docs/ui-design.md`

## Goal

`pgsd web` starts a local web server and opens the browser on a UI that
reproduces the reference design pixel for pixel — including the fake terminal
titlebar (traffic lights, tmux indicator), header, sidebar tree, tabbar, vim
modeline and `:` command bar — but drives **real databases** through the same
`application/` use cases as the CLI and TUI.

## Decisions taken in brainstorming

| Topic | Decision |
|---|---|
| Purpose | Real local tool: `pgsd web` on `127.0.0.1`, real DB, shares use cases with the TUI. Not a static demo, not a shared team server. |
| Fidelity | Exactly as drawn, terminal chrome included. Titlebar text shows real data. |
| Panels without a data source | Hidden, same list as the TUI (`docs/ui-design.md` §10). Nothing fake is shown. |
| Architecture | Starlette + uvicorn backend; frontend ported from the reference JSX, bundled with esbuild, built assets shipped in the package. |
| Routing | URL per view via the History API (no router library). |

Rejected: server-rendered HTML + vanilla JS (rewrites all seven views, drifts
from the drawing); `textual serve` (shows the Textual TUI, not the drawn
design).

## Non-goals

- Multi-user or remote access, authentication beyond the per-launch token.
- Mobile/responsive layout. Desktop only, as drawn (`width=1440`).
- The hidden panels: AI review, dependency graph, lock/duration estimates,
  row counts, preflight probes, per-delta accept/skip, pause/continue,
  executable rollback, editable settings. They return when the backend has
  the data, in both TUI and web at once.
- A JavaScript test framework, TypeScript, a state-management library.

## 1. Architecture and components

The web adapter is the `presentation.web` package in `src/presentation/web/`,
nested under the existing presentation layer. Layer packages remain top-level
(`src/domain/`, `src/presentation/`, … — flat layout, ADR-0013). Shared,
Textual-free presentation code stays alongside it in `presentation`.

```
src/presentation/
  workflow.py      NEW — async orchestration extracted from tui/app.py;
                   used by TUI and web
  viewdata.py      NEW — pure display helpers extracted from tui/ (object
                   names, snapshot lookup, inline changes, tree rows, counts)
  cli/commands/web.py   NEW — `pgsd web`; the only module outside
                    `presentation.web` that imports it
  web/            package `presentation.web` (shipped in the wheel)
  __init__.py, py.typed
  launch.py      token, free port, uvicorn on 127.0.0.1, open browser
  server.py      Starlette app: routes, security middleware, static, SPA
                 fallback
  api.py         JSON handlers; call presentation.workflow
  session.py     in-memory state: profile, comparison, plan, written bundle,
                 validated bundle, apply runs (single user, like TuiSession)
  runs.py        apply run registry: event buffer, SSE replay, cancel
  serialize.py   application results -> JSON view models (uses viewdata.py)
  static/        built output: index.html, theme.css, app.js, fonts/
  frontend/      JSX sources, package.json, build script — NOT shipped
```

- Command: `pgsd web [--port 0] [--no-open] [--config PATH]`. Port `0`
  picks a free port. The server always binds `127.0.0.1`; there is no
  `--host` option.
- Dependencies are built with the existing `presentation/composition.py`
  (`TuiDependencies`, `open_inspector`, `compare_conninfo`,
  `check_connectivity`, writer/reader factories). Web is a third presentation
  adapter next to CLI and TUI.
- New optional extra `[web]` = `starlette`, `uvicorn`. CLI-only users do not
  install them. `pgsd web` without the extra exits with code 2 and the hint
  `pip install 'pgschemadiff[web]'`. `httpx` is added to `dev` for
  `starlette.testclient`; `dev` also pulls `starlette` and `uvicorn` so CI
  type-checks and tests `web`.
- Packaging (hatch): `src/presentation` already includes `presentation.web`;
  both wheel and sdist exclude `src/presentation/web/frontend/`. So
  `node_modules/` and JSX never ship; `static/` does. `scripts/check_dist.py`
  checks `presentation/web/` files and forbids any
  `presentation/web/frontend/` entry.
- Tooling: no extra root package is needed; mypy already covers `src/`.
- Import-linter: `presentation.web` stays within the adapter boundary:
  1. Other layers and presentation modules must not import `presentation.web`,
     except `presentation.cli.commands.web -> presentation.web.launch`
     (`ignore_imports`).
  2. `presentation.web` must not import `textual`, `presentation.tui`,
     `presentation.cli`, or `infrastructure` directly
     (`allow_indirect_imports = true`, since `composition.py` legitimately
     reaches infrastructure).
  3. `presentation.tui` must not import `starlette`, `uvicorn`.
  `workflow.py` and `viewdata.py` import neither Textual nor Starlette.
- Nesting under `presentation` avoids exposing a generic `web` root package.
- State lives in the server process. Stopping the server drops it, as with
  the TUI. Migration history is always read from the target database.

### Extracting `workflow.py`

`tui/app.py` currently holds real orchestration, not just widgets:
invalidating comparison/migration/apply state when the profile changes,
the source-state guard before apply (`verify_source_state`, legacy format
skip, dry-run connectivity check), mapping `PsycopgError` /
`psycopg_pool.PoolTimeout` to user messages, and serialising history I/O with
a lock. Copying it into the web layer would create two versions that drift.

The plan moves the Textual-free parts into `presentation/workflow.py` as
plain async functions/classes taking dependencies explicitly and reporting
progress through callbacks. `tui/app.py` keeps its workers and messages but
delegates to `workflow.py`. Only what the web needs is moved. Existing TUI
tests must pass with unchanged assertions — that is the proof the extraction
did not change behaviour.

The same applies to pure display data (grouping deltas by schema, add/mod/del
counts, the sidebar tree): if `tui/` already computes it widget-free, it is
moved to a shared module (as `report/model.py` does for the HTML report)
instead of being rewritten in `web/serialize.py`. That module is
`presentation/viewdata.py`.

## 2. API

All routes under `/api`, JSON bodies and responses.

| View | Method and path | Calls |
|---|---|---|
| Connection | `GET /api/profiles` | `ProfileLoader`; never returns passwords |
| | `POST /api/profiles/{name}/test` | `check_connectivity` on source and target concurrently |
| | `POST /api/profiles/{name}/select` | select profile; clears comparison, migration and apply state |
| Overview, Diff, sidebar | `POST /api/compare` | `compare_conninfo` (profile target as current side, as the TUI does); stores the result; returns the comparison view model (stats, change table, schema tree) |
| Diff | `GET /api/diff/{delta_id}` | one delta: side-by-side definitions, inline changes, tree rows, forward SQL when a plan exists; computed on request so large diffs stay cheap |
| | `GET /api/comparison` | current result or `null` (used after reload / deep link) |
| Migration | `POST /api/migration` `{max_risk}` | `generate_migration` + `render_bundle`; forward and rollback SQL, units, risk |
| | `POST /api/migration/write` `{output_dir}` | `FilesystemMigrationWriter` |
| Apply | `POST /api/apply/bundle` `{path?}` | `load_bundle` from `path`, default the bundle last written by `/api/migration/write`; as in the TUI, apply always runs a bundle saved on disk |
| | `POST /api/apply` `{dry_run, approve_destructive, lock_timeout_ms, statement_timeout_ms}` | guard, then dry-run or `apply_migration`; returns `{run_id}` |
| | `GET /api/apply/{run_id}` | run summary and status |
| | `GET /api/apply/{run_id}/events` | SSE stream of `ApplyEvent` |
| | `POST /api/apply/{run_id}/cancel` | cancel the run |
| History | `GET /api/history` | `list_migration_history` on the target |
| Settings | `GET /api/settings` | read-only: config path, theme default, capabilities |
| All | `GET /api/capabilities` (also embedded in `/api/settings`) | flags for hidden panels, all `false` today |

Rules:

- **Errors:** HTTP 4xx/5xx with `{"error": "<message>"}`. Messages are the
  exact strings the TUI shows today (English; the TUI never used the CLI i18n
  catalog), defined once in `workflow.py` and shared by both adapters. No
  stack traces, no full DSNs.
- **Long operations** (`compare`, `migration`) are request/response; the
  request waits until done and the frontend shows the busy state. Connection
  failures are bounded by the existing pool open timeout in
  `composition.py`. Only apply streams.
- **Exclusivity:** one operation of each kind at a time (compare, migration,
  bundle load, apply). A second concurrent one gets `409`, mirroring the
  TUI's `exclusive=True` workers. Starting compare or selecting a profile
  while an apply is running gets `409`.
- `lock_timeout_ms` / `statement_timeout_ms` are validated against the same
  range as `presentation/timeouts.py` (0 to 24 h).

## 3. Frontend

### Sources and build

- `src/presentation/web/frontend/` holds the JSX ported from `chrome.jsx`, `views-a.jsx`,
  `views-b.jsx`, `app.jsx`, keeping component names and DOM structure.
  `theme.css` is copied verbatim, including the button/toggle fixes from the
  design chat.
- `src/presentation/web/frontend/package.json` pins `react@18.3.1`, `react-dom@18.3.1` and
  `esbuild`. `npm run build` produces a single minified production bundle
  `src/presentation/web/static/app.js`. Babel standalone and
  unpkg are not used.
- `static/app.js` is committed. The wheel and Python CI need no Node. A CI
  job rebuilds and runs `git diff --exit-code` on `src/presentation/web/static/` so a source
  change without a rebuild fails.
- JetBrains Mono (OFL) is self-hosted as `woff2` in `src/presentation/web/static/fonts/` with its
  license file. No Google Fonts request; the UI works with no internet
  access.
- Package data: see Packaging in section 1.

### Data instead of `window.DATA`

- `api.js` wraps fetch and SSE. `App` owns a single state object (profile,
  comparison, migration, apply run, history); views receive props instead of
  reading mock data.
- Hard-coded counts in the drawing (`25`, `+4 ~6 -2 !1`, history `9`) come
  from real data.
- Titlebar: `pgschemadiff — <profile> — <source db> → <target db> — <cols>×<rows>`,
  cols/rows computed from the viewport and the mono character width. Traffic
  lights and `tmux 0:pgsd*` stay as decoration.
- Hidden panels: components render only when the matching `capabilities`
  flag is `true`. The drawing code stays in the port.

### Routing

History API, a small module listening to `pushState` / `popstate`; no
library.

| URL | View |
|---|---|
| `/` | redirect to `/overview` |
| `/connection`, `/overview`, `/migration`, `/history`, `/settings` | that view |
| `/diff/<delta_id>?mode=side\|inline\|tree` | Diff view on that delta (`d0001`…, the IDs the TUI and the bundle use) and mode |
| `/apply` | Apply view |
| `/apply/<run_id>` | Apply view on that run; SSE replays its log |

- Chords (`gc go gd gm ga gh gs`), tab clicks, sidebar clicks and `:diff
  users` all `pushState`, so browser Back/Forward follows navigation. `Esc`
  does not change the URL.
- Server: every GET outside `/api` and `/static` returns `index.html` (cookie
  still required).
- Keyed by delta ID, not object name: one object can carry several deltas
  (e.g. two column changes on `public.users`), and the TUI diff view already
  navigates by delta ID. The qualified object name is shown in the title.
- Deep link without data (e.g. `/diff/d0003` before any compare):
  the page calls `GET /api/comparison`; if empty it shows an empty state
  "not compared yet — choose a profile and compare" with a link to
  `/connection`. Unknown object: "not found" plus the list of changed
  objects. It never compares implicitly.
- Title bar and status bar reflect the current view and object.

### Interaction

- Everything from the reference stays: chords, `gT`, `:` command bar, `?`
  help, `Esc`, sidebar click to diff.
- Theme persisted in `localStorage` (wrapped in try/catch), default Mocha.
- `:` commands only navigate. `:apply` opens the Apply view; applying
  always needs the button and the confirmation modal.
- `min-width` about 1280 px; narrower windows scroll horizontally.

## 4. Apply flow and security

### Apply

1. `POST /api/apply/bundle` loads a bundle saved on disk (default: the one
   just written from the Migration view)
   and returns units, statements, highest risk.
2. **apply now** opens a confirmation modal matching the TUI
   `confirm_dialog`: target database, unit count, risk. If the bundle has
   destructive changes, the "approve destructive" checkbox must be ticked
   before the button enables; its value is sent as `approve_destructive`.
   The server never defaults it to `true`.
3. `POST /api/apply` starts an asyncio task running `workflow.py`:
   source-state guard (`verify_source_state`), then the dry-run connectivity
   check or `apply_migration` under the history I/O lock. It returns
   `{run_id}` at once.
4. `on_event` appends each `ApplyEvent` (`RunStarted`, `UnitStarted`,
   `StatementStarted`, `StatementFinished`, `UnitFinished`, `UnitFailed`,
   `RunFinished`, `RunCancelled`) plus guard outcomes to the run's buffer.
   `GET /api/apply/{run_id}/events` streams them as SSE with increasing
   `id`; reconnecting with `Last-Event-ID` replays what was missed. The
   stream ends after the terminal event.
5. Closing the tab does **not** cancel the run. It is cancelled only by
   `POST /api/apply/{run_id}/cancel` (after a confirm) or by Ctrl+C on the
   server; both take the same cancellation path as the TUI, stopping at a
   transactional unit boundary as `apply_migration` already handles.
6. The progress bar and live log are drawn from real events. Pause/continue
   stays hidden.

### Security

The server holds DB credentials and can run DDL; any other site open in the
browser is a potential attacker.

- **Bind `127.0.0.1` only.** No `--host` option.
- **Per-launch token:** `secrets.token_urlsafe(32)` at start-up; the browser
  opens `/<path>?token=…`. That request sets cookie
  `pgsd_session=<token>; HttpOnly; SameSite=Strict; Path=/` and redirects to
  the same path without `token`. Every other request needs the cookie
  (compared with `secrets.compare_digest`): `/api` answers `401` JSON, page
  routes answer a plain `401` page telling the user to open the URL printed
  in the terminal. The terminal prints the full URL.
- **DNS rebinding:** `Host` must be `127.0.0.1:<port>` or `localhost:<port>`,
  else `400`.
- **CSRF:** POST requests require `Content-Type: application/json` and an
  `Origin` equal to the server's origin, else `403`.
- **Headers:** `Content-Security-Policy: default-src 'self'; style-src
  'self' 'unsafe-inline'` (React `style` attributes), `X-Content-Type-Options:
  nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on
  `/api`.
- **No secrets out:** responses and logs carry host, database, role, SSL
  mode — never passwords or full DSNs.
- **File paths** (`output_dir`, bundle path): same trust as the CLI, since
  the user owns the machine. Resolved and reported clearly; not sandboxed.

## 5. Testing

### Unit

- `workflow.py` tested directly with fakes, the way the TUI tests build their
  dependencies. All existing TUI tests stay green with unchanged assertions.
- `web/serialize.py`: syrupy snapshots of each view model (stats, change
  table, tree, diff in three modes, migration, history) built from existing
  comparison fixtures.
- API via `starlette.testclient` with fake dependencies:
  - each endpoint: one success case and one error case; errors carry the
    workflow message and no traceback;
  - `409` on concurrent operations of the same kind and on compare during
    apply;
  - SSE: event order, terminal event last, `Last-Event-ID` replay;
  - apply with destructive deltas and no `approve_destructive` is refused;
  - SPA fallback: `/diff/x` returns `index.html`, `/api/unknown` returns
    `404` JSON.
- Security, one test per rule: no cookie `401`; wrong `Host` `400`; POST with
  foreign `Origin` or non-JSON content type `403`; token exchange keeps the
  path and strips `token`; CSP and other headers present; a fixture profile
  password never appears in any JSON response produced across the suite.
- `pgsd web` without the `[web]` extra: exit code 2 and the install hint.
- Import-linter: the three new contracts are KEPT.

### Integration (PG18 container, existing integration marker)

One end-to-end flow through `TestClient` with real composition: compare →
generate → apply dry-run → real apply → SSE ends with `RunFinished` →
`/api/history` lists the run → compare again shows no deltas.

### Frontend

- CI build-freshness job (`npm ci && npm run build && git diff --exit-code`).
- Manual visual check during implementation: `pgsd web` on a real database
  next to the reference in a browser, each of the seven views, Mocha and
  Latte; outcome recorded in the review log. Playwright e2e is added when the
  UI changes often enough that a manual pass is not enough.

## Documentation

- `docs/ui-design.md`: new section on the web adapter (same contract, hidden
  panels list shared).
- `README.md` / user guide: `pgsd web`, the `[web]` extra, the token URL.
- `docs/TASKS.md`, `docs/ROADMAP.md`: Phase 6 row for P6-WEB-01.
