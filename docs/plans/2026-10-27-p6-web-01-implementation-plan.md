# P6-WEB-01 — Local web UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `pgsd web` serves, on `127.0.0.1`, a browser UI that reproduces `docs/ui-design/reference/` (terminal chrome included) and drives real databases through the same use cases as the TUI.

**Architecture:** Two Textual-free shared modules are extracted from the TUI first (`presentation/viewdata.py`, `presentation/workflow.py`) so TUI and web cannot drift. The `presentation.web` adapter lives under `src/presentation/web/` and holds a Starlette app (security middleware, JSON API, SSE apply stream) plus the built frontend in `src/presentation/web/static/`. The frontend is the reference JSX ported into `src/presentation/web/frontend/` and bundled once with esbuild; the bundle is committed, so the wheel needs no Node.

**Tech Stack:** Python 3.13, Starlette, uvicorn, httpx (tests), pytest + syrupy, React 18.3.1, esbuild 0.24.0, JetBrains Mono (self-hosted woff2).

**Spec:** `docs/specs/2026-10-27-p6-web-ui-design.md` — read it first; it wins on any conflict.

## Global Constraints

- Layout keeps layer packages top-level (ADR-0013); web adapter is nested as `presentation.web`, not a sixth root package.
- Server binds `127.0.0.1` only. No `--host` option.
- `[web]` extra = `starlette`, `uvicorn`. `dev` extra adds `starlette`, `uvicorn`, `httpx`.
- `pgsd web` without the extra: exit code 2, stderr hint `pip install 'pgschemadiff[web]'`.
- Error messages are the exact English strings the TUI shows today, defined once in `presentation/workflow.py`.
- No response, log line or SSE event contains a password or a full DSN (`ConnectionInfo.dsn()`); only `host`, `port`, `database`, `user`.
- Panels without a data source stay hidden (`docs/ui-design.md` §10); `capabilities` flags are all `false`.
- `:` commands only navigate; nothing writes to a database without the button + confirmation modal.
- React `18.3.1`, react-dom `18.3.1`, esbuild `0.24.0`, exact pins, `package-lock.json` committed.
- `src/presentation/web/frontend/` is never shipped; `src/presentation/web/static/` always is.
- TUI tests keep their assertions. Only `monkeypatch` targets that move to `workflow.py` may change.
- Every task ends with: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/ tests/`, `uv run lint-imports`, targeted `pytest`. Final task runs the full unit suite.
- Commit after each task (message style `feat(web): …`, `refactor(tui): …`, ends with the repo's `Co-Authored-By` line). Never commit `src/presentation/report/html.py` or its snapshot unless the task touches them (they may hold the owner's unrelated work in progress).

## File map

| File | Responsibility | Task |
|---|---|---|
| `src/presentation/viewdata.py` | Pure display helpers shared by TUI and web | 1 |
| `src/presentation/workflow.py` | Async orchestration + user messages shared by TUI and web | 2 |
| `src/presentation/tui/**` | Delegate to the two modules above | 1, 2 |
| `pyproject.toml`, `scripts/check_dist.py`, `.github/workflows/ci.yml` | Extra, packaging, linters, CI | 3, 8 |
| `src/presentation/cli/commands/web.py`, `src/presentation/cli/main.py` | `pgsd web` command | 3 |
| `src/presentation/web/__init__.py`, `py.typed` | Package | 3 |
| `src/presentation/web/server.py` | `create_app`, security middleware, static + SPA fallback | 4 |
| `src/presentation/web/launch.py` | Token, socket, uvicorn, browser | 4 |
| `src/presentation/web/session.py` | `WebSession` state + exclusivity | 5 |
| `src/presentation/web/serialize.py` | JSON view models | 5 |
| `src/presentation/web/api.py` | Non-apply endpoints | 6 |
| `src/presentation/web/runs.py` | Apply run registry, SSE | 7 |
| `src/presentation/web/frontend/**` | JSX sources, build | 8–11 |
| `src/presentation/web/static/**` | Built assets (committed) | 8–11 |
| `tests/unit/presentation/test_viewdata.py`, `test_workflow.py` | Unit | 1, 2 |
| `tests/unit/web/**` | Unit | 3–7 |
| `tests/integration/test_web_flow.py` | PG18 end-to-end | 12 |
| `docs/**`, `README.md` | Docs | 13 |

---

### Task 1: Extract `presentation/viewdata.py`

**Files:**
- Create: `src/presentation/viewdata.py`
- Modify: `src/presentation/tui/screens/main.py` (remove `_op_status`, `_object_name`, `_object_key`, `_snapshot_objects`, `_SCHEMA_COLLECTIONS`; import from viewdata)
- Modify: `src/presentation/tui/views/diff.py` (remove `_DELTA_METADATA`, `_CHILD_OBJECT_FIELDS`, `_value_text`, `_nested_models`, `_find_snapshot_object`, `_inline_changes`, `_qualified_name`; `_tree_lines` / `_model_fields` become thin wrappers over `tree_rows`)
- Modify: `src/presentation/tui/views/overview.py` (remove `STAT_CARD_BY_OP`, `_object_name`, inline counting; use `change_counts`)
- Modify: `src/presentation/tui/app.py` (import `qualified_name` from viewdata instead of `views.diff._qualified_name`)
- Test: `tests/unit/presentation/test_viewdata.py`

**Interfaces — Produces:**

```python
# src/presentation/viewdata.py
STAT_CARD_BY_OP: dict[DeltaOp, str]          # CREATE->"added", ALTER/RENAME/REPLACE->"modified", DROP->"dropped"
def op_status(op: DeltaOp) -> str            # "add" | "del" | "mod"
def object_name(ref: ObjectRef) -> str       # "users.email" for children, "f(int4)" for routines
def qualified_name(ref: ObjectRef) -> str    # "public.users.email", "public.f(int4)"
def object_key(ref: ObjectRef) -> str        # stable sort key, as main.py today
def snapshot_objects(comparison: SchemaComparisonResult) -> tuple[
    dict[str, ObjectRef], dict[str, dict[ObjectKind, set[ObjectRef]]], set[ObjectRef]]
def status_by_ref(deltas: DeltaSet) -> dict[ObjectRef, str]   # merge rule from MainScreen.update_tree
def change_counts(assessed: tuple[tuple[str, RiskAssessment], ...]) -> dict[str, int]
    # keys: added, modified, dropped, blocked
def value_text(value: object) -> str
def find_snapshot_object(snapshot: BaseModel, target: ObjectRef) -> BaseModel | None
def inline_changes(delta: DeltaBase, source_object: BaseModel | None,
                   target_object: BaseModel | None) -> tuple[str, ...]
def tree_rows(label: str, value: object, depth: int = 0) -> Iterator[tuple[int, str, str | None]]
    # (depth, label, value_text or None for a branch line) — same traversal as diff._tree_lines
def model_rows(model: BaseModel, depth: int = 0) -> Iterator[tuple[int, str, str | None]]
```

Bodies are **moved verbatim** from the TUI functions listed above (rename only: drop the leading underscore). `tree_rows` is `_tree_lines` with `Static(markup(...))` replaced by yielding `(depth, label, value)`; `_tree_lines` in `diff.py` becomes:

```python
def _tree_lines(label: str, value: object, depth: int) -> Iterator[Static]:
    for row_depth, row_label, row_value in tree_rows(label, value, depth):
        indent = "  " * row_depth
        if row_value is None:
            yield Static(markup("$indent$label:", indent=indent, label=row_label), classes="tree-line")
        else:
            yield Static(
                markup("$indent$label: $value", indent=indent, label=row_label, value=row_value),
                classes="tree-line",
            )
```

`change_counts`:

```python
def change_counts(assessed: tuple[tuple[str, RiskAssessment], ...]) -> dict[str, int]:
    counts = dict.fromkeys(("added", "modified", "dropped"), 0)
    for _delta_id, assessment in assessed:
        counts[STAT_CARD_BY_OP[assessment.delta.op]] += 1
    counts["blocked"] = sum(a.level is RiskLevel.BLOCKED for _id, a in assessed)
    return counts
```

`status_by_ref` is the loop in `MainScreen.update_tree`:

```python
def status_by_ref(deltas: DeltaSet) -> dict[ObjectRef, str]:
    statuses: dict[ObjectRef, str] = {}
    for delta in deltas:
        status = op_status(delta.op)
        existing = statuses.get(delta.target)
        statuses[delta.target] = status if existing is None or existing == status else "mod"
    return statuses
```

- [x] **Step 1: Write failing tests** in `tests/unit/presentation/test_viewdata.py`. Reuse the comparison builders in `tests/unit/test_tui.py` (copy the minimal `Database`/`Table`/`Column` construction used there; do not import from the test module). Cover:
  - `op_status` for each `DeltaOp`;
  - `object_name` / `qualified_name` for a table, a column (parent) and a function with `arg_signature`;
  - `status_by_ref`: create + alter on one ref → `"mod"`; two creates → `"add"`;
  - `change_counts` on a set with one create, one drop, one alter and one BLOCKED assessment;
  - `inline_changes` for an `old_*`/`new_*` pair (`"type: 'int4' → 'int8'"` style line) and a drop (`"- "` prefix);
  - `tree_rows` on a nested model yields a branch row `(0, "delta", None)` then leaf rows with depth 1;
  - `find_snapshot_object` finds a column through its parent table.
- [x] **Step 2: Run** `uv run pytest tests/unit/presentation/test_viewdata.py -q` — expect `ModuleNotFoundError: presentation.viewdata`.
- [x] **Step 3: Create `viewdata.py`** by moving the bodies; update the four TUI modules to import from it. Delete the moved private functions from the TUI modules (no re-exports).
- [x] **Step 4: Run** `uv run pytest tests/unit/presentation/test_viewdata.py tests/unit/test_tui.py tests/unit/presentation -q` — all pass, TUI snapshot tests unchanged (`--snapshot-update` is NOT allowed here).
- [x] **Step 5: Gate + commit** `refactor(tui): extract pure display helpers into presentation.viewdata`.

---

### Task 2: Extract `presentation/workflow.py`

**Files:**
- Create: `src/presentation/workflow.py`
- Modify: `src/presentation/tui/app.py` (delegate; keep workers, messages, session bookkeeping, `CancelledError` handling)
- Modify: `tests/unit/test_tui.py`, `tests/unit/presentation/test_tui_*.py` — only `monkeypatch.setattr(tui_app_module, "<name>", …)` targets for `_check_connectivity`, `open_inspector`, `generate_migration`, `render_bundle`, `apply_migration` move to `workflow_module` (11 call sites in this checkout). No assertion changes.
- Test: `tests/unit/presentation/test_workflow.py`

**Interfaces — Produces:**

```python
# src/presentation/workflow.py
class WorkflowError(Exception):
    """User-facing failure; ``str(error)`` is the exact message to show."""

class ApplyFailed(WorkflowError):
    def __init__(self, message: str, result: ApplyResult | None = None) -> None: ...
    result: ApplyResult | None

# Messages copied verbatim from tui/app.py
MSG_NO_PROFILE = "No profile selected."
MSG_PROFILES_FAILED = "Could not load profiles."
MSG_CONNECT_FAILED = "Could not connect to one or both databases."
MSG_INSPECT_FAILED = "Could not inspect database schemas."
MSG_DIFF_FAILED = "Could not compare database schemas."
MSG_COMPARE_FAILED = "Comparison failed."
MSG_GENERATE_FAILED = "Could not generate migration bundle."
MSG_SAVE_FAILED = "Could not save migration bundle."
MSG_BUNDLE_FAILED = "Could not load migration bundle."
MSG_BLOCKED_UNIT = "Migration bundle contains a BLOCKED unit and cannot be applied."
MSG_DB_CONNECTION_FAILED = "Database connection failed."
MSG_APPLY_FAILED = "Migration apply failed."
MSG_SOURCE_VERIFY_FAILED = "Could not verify source schema state."
MSG_DRY_RUN_PASSED = "Dry-run connectivity check passed; no migration SQL or history was touched."
MSG_APPLY_FINISHED = "Migration apply finished."
MSG_APPLY_CANCELLED = ("Cancelled — earlier units remain applied; an in-flight non-transactional "
                       "statement may be indeterminate.")
MSG_DRY_RUN_CANCELLED = "Dry-run cancelled."
MSG_HISTORY_INCOMPATIBLE = "History unavailable (incompatible layout)."
MSG_HISTORY_FAILED = "Could not load migration history."
MSG_HISTORY_EMPTY = "No migration history found."

async def load_profiles(deps: TuiDependencies) -> list[Profile]          # to_thread(loader.load); WorkflowError(MSG_PROFILES_FAILED)
def check_profile_supported(profile: Profile) -> None                     # WorkflowError("unsupported profile filters"/"unsupported profile mode")
def comparison_error_message(exc: Exception) -> str                       # body of PgsdApp._comparison_error_message
async def compare_profile(deps: TuiDependencies, profile: Profile) -> SchemaComparisonResult
    # compare(target.dsn(), source.dsn(), schemas or None) then relabel source/target by profile role;
    # raises WorkflowError(comparison_error_message(exc)) on failure
async def generate(comparison: SchemaComparisonResult, profile: Profile | None,
                   max_risk: RiskLevel) -> tuple[MigrationPlan, RenderedBundle]
    # RiskGateError -> WorkflowError(str(error)); other -> WorkflowError(MSG_GENERATE_FAILED)
async def write_bundle(deps: TuiDependencies, plan: MigrationPlan, output_dir: Path) -> Path
async def load_bundle_from(deps: TuiDependencies, path: Path) -> ValidatedBundle
def has_blocked_unit(bundle: ValidatedBundle) -> bool
def has_destructive_unit(bundle: ValidatedBundle) -> bool
async def verify_target_state(deps: TuiDependencies, profile: Profile, bundle: ValidatedBundle,
                              *, dry_run: bool) -> GuardResult
    # body of _run_apply_source_check minus messaging (includes the dry-run connectivity check);
    # uses module-level open_inspector and
    # check_connectivity (imported from presentation.composition) so tests can patch them here
def source_check_status(result: GuardResult, *, dry_run: bool) -> str
    # dry_run: f"{status} {MSG_DRY_RUN_PASSED}" with MATCH -> "Source state check: match."
    # not dry_run: legacy/resume/applied strings, MATCH -> ""
async def run_apply(deps: TuiDependencies, profile: Profile, bundle: ValidatedBundle, *,
                    lock_timeout_ms: int, statement_timeout_ms: int, approve_destructive: bool,
                    on_event: Callable[[ApplyEvent], None], history_lock: asyncio.Lock) -> ApplyResult
    # PsycopgError/PoolTimeout -> ApplyFailed(MSG_DB_CONNECTION_FAILED); RiskGateError -> ApplyFailed(str);
    # ApplyMigrationError -> ApplyFailed(MSG_APPLY_FAILED, error.result if ApplyResult);
    # other -> ApplyFailed(MSG_APPLY_FAILED); CancelledError propagates
async def read_history(deps: TuiDependencies, profile: Profile,
                       history_lock: asyncio.Lock) -> tuple[MigrationHistoryRun, ...]
    # MigrationHistoryUnavailableError -> WorkflowError(MSG_HISTORY_INCOMPATIBLE); other -> MSG_HISTORY_FAILED
```

The source-state strings for `source_check_status` are the ones in `PgsdApp.on_apply_source_check_finished` today (copy them exactly). `verify_target_state` maps `SourceStateMismatchError` to `WorkflowError(str(error))`, `PsycopgError`/`PoolTimeout` to `MSG_DB_CONNECTION_FAILED`, other errors to `MSG_SOURCE_VERIFY_FAILED` — or `MSG_APPLY_FAILED` when the dry-run connectivity step failed (same rule as `checking_connectivity` today).

- [x] **Step 1: Write failing tests** in `tests/unit/presentation/test_workflow.py` with fakes (a `TuiDependencies` built like `_migration_dependencies` in `test_tui.py`):
  - `compare_profile` calls `compare(target_dsn, source_dsn, schemas)` and returns source=profile source snapshot;
  - `compare_profile` maps `psycopg.OperationalError` → `MSG_CONNECT_FAILED`, `InspectionError` → `MSG_INSPECT_FAILED`;
  - `check_profile_supported` rejects `ignore_patterns` and `mode != "schema-only"`;
  - `generate` maps `RiskGateError("x")` → `"x"`;
  - `verify_target_state` with `bundle.format_version == 1` returns `SKIPPED_LEGACY` without opening an inspector;
  - `source_check_status` for every `GuardResult` × `dry_run`;
  - `run_apply` maps each exception class as listed; `CancelledError` propagates;
  - `read_history` maps `MigrationHistoryUnavailableError`.
- [x] **Step 2: Run** — expect import failure.
- [x] **Step 3: Implement `workflow.py`**, then rewrite the matching `PgsdApp` coroutines to call it (e.g. `_compare_profile` becomes `try: comparison = await workflow.compare_profile(deps, profile) except WorkflowError as error: post ComparisonFailed(str(error))`). Keep the stale-profile checks in the TUI.
- [x] **Step 4: Move monkeypatch targets** in TUI tests from `tui_app_module` to `workflow_module` (`import presentation.workflow as workflow_module`).
- [x] **Step 5: Run** `uv run pytest tests/unit/presentation/test_workflow.py tests/unit/test_tui.py tests/unit/presentation -q` — all green.
- [x] **Step 6: Gate + commit** `refactor(tui): move orchestration into presentation.workflow`.

---

### Task 3: Package, extra, linters, `pgsd web` command

**Files:**
- Modify: `pyproject.toml`
- Modify: `scripts/check_dist.py`, `tests/unit/test_check_dist.py`
- Create: `src/presentation/web/__init__.py` (docstring only), `src/presentation/web/py.typed`, `src/presentation/web/launch.py` (stub `run()` raising `NotImplementedError` until Task 4)
- Create: `src/presentation/cli/commands/web.py`
- Modify: `src/presentation/cli/main.py`
- Test: `tests/unit/presentation/cli/test_web_command.py`, `tests/unit/test_check_dist.py`

`pyproject.toml` changes:

```toml
[project.optional-dependencies]
web = ["starlette>=0.41", "uvicorn>=0.32"]
dev = [ ...existing..., "starlette>=0.41", "uvicorn>=0.32", "httpx>=0.27" ]

[tool.hatch.build.targets.wheel]
packages = ["src/application", "src/domain", "src/infrastructure", "src/presentation", "src/shared"]
exclude = ["src/presentation/web/frontend"]

[tool.hatch.build.targets.sdist]
include = [ ...existing... ]  # src/presentation already includes presentation.web
exclude = ["src/presentation/web/frontend"]

[tool.ruff.lint.isort]
known-first-party = ["application", "domain", "infrastructure", "presentation", "shared"]

[tool.coverage.run]
source = [ ...existing... ]  # src/presentation already includes presentation.web

[tool.importlinter]
root_packages = ["application", "domain", "infrastructure", "presentation", "shared"]

[[tool.importlinter.contracts]]
name = "Layers do not import the web adapter"
type = "forbidden"
source_modules = [
    "application", "domain", "infrastructure", "presentation.cli",
    "presentation.tui", "presentation.workflow", "presentation.viewdata",
    "presentation.composition", "presentation.timeouts",
    "presentation.i18n_catalog", "presentation.i18n", "presentation.app",
    "presentation.report", "presentation.screens", "presentation.widgets",
    "shared",
]
forbidden_modules = ["presentation.web"]
ignore_imports = ["presentation.cli.commands.web -> presentation.web.launch"]

[[tool.importlinter.contracts]]
name = "Web adapter stays out of TUI, CLI and infrastructure"
type = "forbidden"
source_modules = ["presentation.web"]
forbidden_modules = ["textual", "presentation.tui", "presentation.cli", "infrastructure"]
allow_indirect_imports = true

[[tool.importlinter.contracts]]
name = "TUI does not import the web stack"
type = "forbidden"
source_modules = ["presentation.tui"]
forbidden_modules = ["starlette", "uvicorn"]
```

`src/presentation/cli/commands/web.py`:

```python
"""``pgsd web`` — start the local web UI."""

from __future__ import annotations

from typing import TYPE_CHECKING

import typer

if TYPE_CHECKING:
    from pathlib import Path

_INSTALL_HINT = "The web UI needs extra packages: pip install 'pgschemadiff[web]'"


def launch(*, config_path: Path | None, port: int, open_browser: bool) -> None:
    """Start the web UI, or exit 2 when the optional web dependencies are missing."""
    try:
        from presentation.web.launch import run
    except ModuleNotFoundError as error:
        if error.name in {"starlette", "uvicorn"}:
            typer.echo(_INSTALL_HINT, err=True)
            raise typer.Exit(code=2) from error
        raise
    run(config_path=config_path, port=port, open_browser=open_browser)
```

`main.py` addition (match the surrounding command style):

```python
@app.command("web")
def web_cmd(
    port: int = typer.Option(0, "--port", min=0, max=65535, help="Port on 127.0.0.1 (0 = any free port)."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open a browser."),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to profiles.yaml."),
) -> None:
    """Start the local web UI."""
    launch_web(config_path=config, port=port, open_browser=not no_open)
```

`check_dist.py`: keep `PACKAGES` limited to root packages; add `WEB_STATIC = SOURCE_ROOT / "presentation" / "web" / "static"` and require every file under it (relative to `SOURCE_ROOT`); in `_check_forbidden_files` reject any member containing `presentation/web/frontend/`. Until Task 8 creates `static/`, `WEB_STATIC.rglob` simply yields nothing.

- [x] **Step 1: Tests first.**
  - `test_web_command.py`: (a) monkeypatch `builtins.__import__` (or insert a meta-path finder) so `presentation.web.launch` raises `ModuleNotFoundError(name="starlette")` → `CliRunner().invoke(app, ["web"])` exits 2 and stderr contains `pgschemadiff[web]`; (b) monkeypatch `presentation.web.launch.run` with a recorder → `["web", "--port", "8123", "--no-open"]` calls it with `port=8123, open_browser=False, config_path=None`.
  - `test_check_dist.py`: `("wheel", "presentation/web/frontend/package.json")` and the sdist equivalent are rejected.
- [x] **Step 2: Run** — fail.
- [x] **Step 3: Implement**, `uv sync --extra dev`.
- [x] **Step 4: Run** the two test files + `uv run lint-imports` (now 7 contracts, all KEPT).
- [x] **Step 5: Gate + commit** `feat(web): add web package, [web] extra and pgsd web command`.

---

### Task 4: Server core — security middleware, static, SPA fallback, launch

**Files:**
- Create: `src/presentation/web/server.py`
- Modify: `src/presentation/web/launch.py`
- Test: `tests/unit/web/__init__.py`, `tests/unit/web/conftest.py`, `tests/unit/web/test_security.py`, `tests/unit/web/test_launch.py`

**Interfaces — Produces:**

```python
# src/presentation/web/server.py
COOKIE_NAME = "pgsd_session"

@dataclass(frozen=True)
class ServerConfig:
    token: str
    port: int
    static_dir: Path = Path(__file__).parent / "static"

def create_app(config: ServerConfig, api_routes: Sequence[BaseRoute] = ()) -> Starlette
```

`create_app` builds: `Mount("/static", StaticFiles(directory=static_dir, check_dir=False))`, the `api_routes` under `/api`, a JSON 404 for any other `/api/*`, and a catch-all GET route returning `static_dir / "index.html"` (`FileResponse`). It wraps the app in `SecurityMiddleware` (pure ASGI, so SSE streaming is not buffered):

```python
class SecurityMiddleware:
    def __init__(self, app: ASGIApp, *, token: str, port: int) -> None:
        self._app, self._token = app, token
        self._hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self._origins = {f"http://{host}" for host in self._hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send); return
        request = Request(scope)
        if request.headers.get("host") not in self._hosts:
            await PlainTextResponse("Bad host", 400)(scope, receive, send); return
        supplied = request.query_params.get("token")
        if supplied is not None:
            if not secrets.compare_digest(supplied, self._token):
                await PlainTextResponse("Invalid token", 401)(scope, receive, send); return
            query = urlencode([(k, v) for k, v in request.query_params.multi_items() if k != "token"])
            target = request.url.path + (f"?{query}" if query else "")
            response = RedirectResponse(target, status_code=303)
            response.set_cookie(COOKIE_NAME, self._token, httponly=True, samesite="strict", path="/")
            await response(scope, receive, send); return
        cookie = request.cookies.get(COOKIE_NAME, "")
        if not secrets.compare_digest(cookie, self._token):
            response = (JSONResponse({"error": "Unauthorized."}, 401)
                        if request.url.path.startswith("/api/")
                        else PlainTextResponse(UNAUTHORIZED_PAGE, 401))
            await response(scope, receive, send); return
        if request.method == "POST":
            content_type = request.headers.get("content-type", "").split(";")[0].strip()
            if content_type != "application/json" or request.headers.get("origin") not in self._origins:
                await JSONResponse({"error": "Forbidden."}, 403)(scope, receive, send); return
        await self._app(scope, receive, _with_headers(send, api=request.url.path.startswith("/api/")))
```

`_with_headers` appends on `http.response.start`: `content-security-policy: default-src 'self'; style-src 'self' 'unsafe-inline'`, `x-content-type-options: nosniff`, `referrer-policy: no-referrer`, and for `/api` `cache-control: no-store`. `UNAUTHORIZED_PAGE = "Open the URL printed by `pgsd web` in your terminal."`

`launch.run`:

```python
def run(*, config_path: Path | None, port: int, open_browser: bool) -> None:
    token = secrets.token_urlsafe(32)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", port))
    sock.listen(128)
    bound_port = sock.getsockname()[1]
    deps = create_tui_dependencies(config_path)
    app = build_app(deps, ServerConfig(token=token, port=bound_port))   # build_app arrives in Task 6; until then create_app
    url = f"http://127.0.0.1:{bound_port}/overview?token={token}"
    typer.echo(f"pgsd web: {url}")
    if open_browser:
        webbrowser.open(url)
    uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on")).run(sockets=[sock])
```

(`typer` is available; `launch.py` may import it — the import-linter contract only forbids `presentation.cli`, not `typer`.)

- [x] **Step 1: Tests** (`tests/unit/web/conftest.py` provides `client` = `TestClient(create_app(ServerConfig(token="t", port=8000, static_dir=tmp_static)), base_url="http://127.0.0.1:8000")` with a `tmp_static` containing `index.html` = `"<html>INDEX</html>"`, and an `authed_client` that first GETs `/?token=t`). One test per rule:
  - no cookie: `GET /api/x` → 401 JSON; `GET /overview` → 401 text;
  - wrong `Host` (`base_url="http://evil.test:8000"`) → 400;
  - `GET /diff/d0001?token=t&mode=tree` → 303 to `/diff/d0001?mode=tree` with `Set-Cookie` containing `HttpOnly`, `SameSite=strict`;
  - wrong token → 401;
  - authed `POST /api/x` with `Origin: http://evil.test` → 403; with `text/plain` → 403;
  - authed `GET /diff/d0001` → `INDEX`; authed `GET /api/unknown` → 404 JSON;
  - CSP, nosniff, no-referrer headers present; `/api` adds `no-store`.
  - `test_launch.py`: patch `uvicorn.Server.run`, `webbrowser.open`, `create_tui_dependencies`; `run(port=0, open_browser=True)` prints a URL with `127.0.0.1:<n>` and `token=`, opens the same URL, and the socket is bound to `127.0.0.1`.
- [x] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** — pass.
- [x] **Step 5: Gate + commit** `feat(web): local server with token, host, origin and CSP guards`.

---

### Task 5: `WebSession` and JSON view models

**Files:**
- Create: `src/presentation/web/session.py`, `src/presentation/web/serialize.py`
- Test: `tests/unit/web/test_session.py`, `tests/unit/web/test_serialize.py` (+ syrupy snapshots)

**Interfaces — Produces:**

```python
# src/presentation/web/session.py
class Busy(Exception):
    """Raised when an operation of the same kind (or an apply) is running."""

@dataclass
class WebSession:
    profiles: tuple[Profile, ...] = ()
    selected_profile: Profile | None = None
    comparison: SchemaComparisonResult | None = None
    migration_plan: MigrationPlan | None = None
    rendered_bundle: RenderedBundle | None = None
    written_bundle_path: Path | None = None
    validated_bundle: ValidatedBundle | None = None
    validated_bundle_path: Path | None = None
    active: set[str] = field(default_factory=set)        # "compare" | "migration" | "bundle" | "apply"
    history_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def select_profile(self, profile: Profile | None) -> None   # same invalidation as TuiSession.select_profile
    def clear_migration(self) -> None
    def clear_apply(self) -> None
    @contextmanager
    def exclusive(self, kind: str) -> Iterator[None]:
        # raise Busy if kind in active, or "apply" in active and kind != "apply"
```

```python
# src/presentation/web/serialize.py  (all return plain dict/list/str/int/bool/None)
def connection_json(info: ConnectionInfo) -> dict[str, object]   # host, port, database, user, display — never password/dsn
def profiles_json(session: WebSession, config_path: Path) -> dict[str, object]
    # {"config_path": str, "selected": name|None, "profiles": [{name, source, target, schemas, mode, ignore_patterns}]}
def comparison_json(session: WebSession) -> dict[str, object] | None
    # {"profile", "source_name", "target_name", "counts": change_counts(...),
    #  "changes": [{"delta_id","op","kind","schema","object","qualified_name","risk","reason"}],
    #  "tree": [{"name","status","groups":[{"kind","label","objects":[{"name","kind","status","delta_ids"}]}]}],
    #  "extensions": [{"name","status","delta_ids"}]}
def diff_json(session: WebSession, delta_id: str) -> dict[str, object] | None
    # {"delta_id","op","kind","qualified_name","risk","reason",
    #  "side": {"source": {"model": str, "rows": [[d, label, value]]} | None, "target": ... },
    #  "inline": [str], "tree": [[d, label, value]],   # sections: delta, before definition, after definition
    #  "forward_sql": [str] | None, "neighbours": {"previous": id|None, "next": id|None}, "all_ids": [str]}
def migration_json(session: WebSession) -> dict[str, object] | None
    # {"plan_id","slug","overall_max_risk","up_sql": str,"down_sql": str,"line_count","bytes","sha256",
    #  "units":[{"index","max_risk","transactional","delta_ids","statement_count"}],
    #  "written_path": str|None}
def bundle_json(bundle: ValidatedBundle, path: Path) -> dict[str, object]
    # {"path","id","slug","format_version","overall_max_risk","delta_count",
    #  "units":[{"index","transactional","max_risk","delta_ids","statements"}],
    #  "has_blocked","has_destructive"}
def event_json(event: ApplyEvent) -> dict[str, object]      # {"type": type(event).__name__, **dataclasses.asdict(event)}
def result_json(result: ApplyResult | None) -> dict[str, object] | None   # dataclasses.asdict
def history_json(runs: tuple[MigrationHistoryRun, ...]) -> list[dict[str, object]]   # datetimes as ISO 8601
CAPABILITIES: dict[str, bool] = {"ai_review": False, "dependency_graph": False, "lock_estimates": False,
    "row_counts": False, "preflight_probes": False, "delta_selection": False, "pause_apply": False,
    "executable_rollback": False, "editable_settings": False}
```

The tree uses `viewdata.snapshot_objects`, `status_by_ref`, `object_key` (sort) and `object_name`, with the `_KIND_LABELS` order from `tui/screens/main.py` (move `_KIND_LABELS` into `viewdata.py` as `KIND_LABELS` in this task if it is still private there). `delta_ids` for an object = IDs from `assess_deltas` whose `delta.target` equals the ref. `forward_sql` reproduces `DiffView._migration_statements`. `diff_json` returns `None` for an unknown ID.

- [x] **Step 1: Tests.**
  - `test_session.py`: `select_profile` clears comparison/migration/apply; `exclusive("compare")` twice → `Busy`; `exclusive("compare")` while `"apply"` active → `Busy`; leaving the context removes the kind even on exception.
  - `test_serialize.py`: snapshot each function on a fixture comparison (one create table, one column alter, one drop) and a fixture plan/bundle; assert `"secret"` (fixture password) appears in no serialized output (`json.dumps` of every result); `diff_json(..., "nope") is None`.
- [x] **Step 2–4:** run (fail) → implement → run (pass; create snapshots with `--snapshot-update` and review them).
- [x] **Step 5: Gate + commit** `feat(web): session state and JSON view models`.

---

### Task 6: API endpoints (everything except apply execution)

**Files:**
- Create: `src/presentation/web/api.py`
- Modify: `src/presentation/web/launch.py` (use `build_app`)
- Test: `tests/unit/web/test_api.py`

**Interfaces — Produces:**

```python
# src/presentation/web/api.py
@dataclass
class WebContext:
    deps: TuiDependencies
    session: WebSession
    runs: RunRegistry | None = None     # set in Task 7

def build_app(deps: TuiDependencies, config: ServerConfig) -> Starlette
    # create_app(config, api_routes=routes(WebContext(deps, WebSession())))
def routes(ctx: WebContext) -> list[Route]
```

Handlers (each wraps work in `try/except WorkflowError → 4xx {"error": str(e)}`, `Busy → 409 {"error": "Another operation is running."}`):

| Route | Behaviour |
|---|---|
| `GET /profiles` | lazy `workflow.load_profiles` on first call; `profiles_json` |
| `POST /profiles/{name}/select` | 404 unknown; `Busy` if apply active; `session.select_profile` |
| `POST /profiles/{name}/test` | `asyncio.gather(check_connectivity(source.dsn()), check_connectivity(target.dsn()), return_exceptions=True)` → `{"source": "ok"|"failed", "target": …}` (never the exception text) |
| `POST /compare` | 400 `MSG_NO_PROFILE`; `check_profile_supported`; `exclusive("compare")`; `workflow.compare_profile`; store; clear migration; `comparison_json` |
| `GET /comparison` | `comparison_json` or `null` |
| `GET /diff/{delta_id}` | 404 if no comparison or unknown ID; `diff_json` |
| `POST /migration` `{max_risk}` | validate `RiskLevel(max_risk)` and not BLOCKED → 400 `MSG_GENERATE_FAILED`; 400 if no comparison (`"Compare schemas before generating a migration."`); `exclusive("migration")`; `workflow.generate`; store; `migration_json` |
| `POST /migration/write` `{output_dir}` | 400 if no plan or empty dir (`MSG_SAVE_FAILED`); `workflow.write_bundle(Path(output_dir).expanduser())`; store path; clear apply |
| `POST /apply/bundle` `{path?}` | default `written_bundle_path`; 400 `"Save a bundle in Migration before applying."` if none; `exclusive("bundle")`; `workflow.load_bundle_from`; store; `bundle_json` |
| `GET /history` | 400 `MSG_NO_PROFILE`; `workflow.read_history(deps, profile, session.history_lock)` → `{"runs": history_json, "status": MSG_HISTORY_EMPTY if empty else ""}` |
| `GET /settings` | `{"config_path", "theme_default": "mocha", "lock_timeout_ms_default": 5000, "statement_timeout_ms_default": 0, "capabilities": CAPABILITIES}` |
| `GET /capabilities` | `CAPABILITIES` |

Request bodies: parse with `await request.json()`; non-object or wrong field types → 400 `{"error": "Invalid request."}`.

- [x] **Step 1: Tests** (fake `TuiDependencies` as in Task 2; client via `build_app` + token exchange; POSTs send `Origin: http://127.0.0.1:8000` and JSON). For each route one success and one error case; plus: compare while `session.active == {"apply"}` → 409; concurrent compare (hold a fake compare on an `asyncio.Event`, fire a second request) → 409; error bodies contain no `"Traceback"`; serialized JSON never contains the fixture password.
- [x] **Step 2–4:** fail → implement → pass.
- [x] **Step 5: Gate + commit** `feat(web): JSON API for profiles, compare, diff, migration, bundle, history`.

---

### Task 7: Apply runs and SSE

**Files:**
- Create: `src/presentation/web/runs.py`
- Modify: `src/presentation/web/api.py` (apply routes, lifespan shutdown)
- Test: `tests/unit/web/test_runs.py`, `tests/unit/web/test_api_apply.py`

**Interfaces — Produces:**

```python
# src/presentation/web/runs.py
TERMINAL = "done"

@dataclass
class ApplyRun:
    id: str                                     # secrets.token_hex(8)
    dry_run: bool
    events: list[dict[str, object]] = field(default_factory=list)
    finished: bool = False
    task: asyncio.Task[None] | None = None
    _waiters: list[asyncio.Future[None]] = field(default_factory=list)

    def push(self, payload: dict[str, object]) -> None:
        # synchronous, so on_event callbacks keep event order and the terminal event is always last
        self.events.append(payload)
        if payload["type"] == TERMINAL:
            self.finished = True
        for waiter in self._waiters:
            if not waiter.done():
                waiter.set_result(None)
        self._waiters.clear()

    async def stream(self, after: int) -> AsyncIterator[tuple[int, dict[str, object]]]:
        index = after
        while True:
            while index < len(self.events):
                yield index, self.events[index]
                index += 1
            if self.finished:
                return
            waiter = asyncio.get_running_loop().create_future()
            self._waiters.append(waiter)
            await waiter

class RunRegistry:
    def start(self, coro_factory: Callable[[ApplyRun], Awaitable[None]], *, dry_run: bool) -> ApplyRun
    def get(self, run_id: str) -> ApplyRun | None
    def current(self) -> ApplyRun | None
    async def cancel(self, run_id: str) -> bool
    async def shutdown(self) -> None            # cancel and await all unfinished tasks

def sse_format(index: int, payload: dict[str, object]) -> str
    # f"id: {index + 1}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"
```

Request model (in `api.py`):

```python
@dataclass(frozen=True)
class ApplyRequest:
    dry_run: bool
    approve_destructive: bool
    lock_timeout_ms: int
    statement_timeout_ms: int
```

Run body (in `api.py`, executed inside `RunRegistry.start`):

```python
async def _apply_body(run: ApplyRun, ctx: WebContext, profile: Profile, bundle: ValidatedBundle,
                      req: ApplyRequest) -> None:
    try:
        guard = await workflow.verify_target_state(ctx.deps, profile, bundle, dry_run=req.dry_run)
        run.push({"type": "status", "message": workflow.source_check_status(guard, dry_run=req.dry_run)})
        if req.dry_run:
            run.push({"type": TERMINAL, "status": "dry-run-passed", "message": workflow.MSG_DRY_RUN_PASSED, "result": None})
            return
        result = await workflow.run_apply(ctx.deps, profile, bundle, lock_timeout_ms=req.lock_timeout_ms,
            statement_timeout_ms=req.statement_timeout_ms, approve_destructive=req.approve_destructive,
            on_event=lambda event: run.push(event_json(event)), history_lock=ctx.session.history_lock)
        run.push({"type": TERMINAL, "status": result.status, "message": workflow.MSG_APPLY_FINISHED, "result": result_json(result)})
    except asyncio.CancelledError:
        message = workflow.MSG_DRY_RUN_CANCELLED if req.dry_run else workflow.MSG_APPLY_CANCELLED
        run.push({"type": TERMINAL, "status": "cancelled", "message": message, "result": None})
        raise
    except workflow.ApplyFailed as error:
        run.push({"type": TERMINAL, "status": "failed", "message": str(error), "result": result_json(error.result)})
    except workflow.WorkflowError as error:
        run.push({"type": TERMINAL, "status": "error", "message": str(error), "result": None})
    finally:
        ctx.session.active.discard("apply")
```

Routes:

| Route | Behaviour |
|---|---|
| `POST /apply` `{dry_run: bool, approve_destructive: bool, lock_timeout_ms: int, statement_timeout_ms: int}` | 400 invalid body or timeouts outside `0..86_400_000`; 400 `MSG_BUNDLE_FAILED` if no validated bundle or `validated_bundle_path != written_bundle_path` when a written path exists; 400 `MSG_BLOCKED_UNIT` if blocked; 400 `"Bundle has DESTRUCTIVE units; approve_destructive is required."` if destructive and not approved (real apply only); 409 if any operation active; mark `"apply"` active; start run → `{"run_id"}` |
| `GET /apply/{run_id}` | 404 unknown; `{"run_id","dry_run","finished","events": count, "last": last payload}` |
| `GET /apply/{run_id}/events` | 404 unknown; `StreamingResponse(media_type="text/event-stream")`, start after `Last-Event-ID` header (int, default 0); ends after the terminal event |
| `POST /apply/{run_id}/cancel` | 404 unknown; 409 if finished; cancel → `{"cancelled": true}` |

`build_app` registers `on_shutdown=[registry.shutdown]` (Ctrl+C path) — the same cancellation the cancel route uses.

- [x] **Step 1: Tests.**
  - `test_runs.py`: `stream(after=2)` yields only events 3..n; a stream started before the terminal event receives it and ends; `cancel` on a running task produces a terminal `cancelled` payload; `shutdown` cancels unfinished runs.
  - `test_api_apply.py` (fake `executor_factory` whose executor drives a fake `apply_migration` via `monkeypatch.setattr(workflow_module, "apply_migration", fake)` emitting `RunStarted`, `UnitStarted`, `UnitFinished`, `RunFinished`): SSE body order ends with `"type":"done"`; reconnect with `Last-Event-ID: 2` returns events from 3; destructive without approval → 400; blocked → 400; dry-run → terminal `dry-run-passed`; second `POST /apply` while running → 409; cancel → terminal `cancelled` with `MSG_APPLY_CANCELLED`; the fixture password never appears in any SSE line.
- [x] **Step 2–4:** fail → implement → pass.
- [x] **Step 5: Gate + commit** `feat(web): apply runs with SSE replay and cancellation`.

---

### Task 8: Frontend toolchain and static shell

**Files:**
- Create: `src/presentation/web/frontend/package.json`, `package-lock.json`, `build.mjs`, `.gitignore` (`node_modules/`)
- Create: `src/presentation/web/frontend/src/main.jsx`, `api.js`, `router.js`, `theme.css` (copied verbatim from `docs/ui-design/reference/theme.css`)
- Create: `src/presentation/web/static/index.html`, `src/presentation/web/static/fonts.css`, `src/presentation/web/static/fonts/JetBrainsMono-{Regular,Medium,SemiBold,Bold}.woff2`, `src/presentation/web/static/fonts/OFL.txt`
- Build output (committed): `src/presentation/web/static/app.js`, `src/presentation/web/static/theme.css`
- Modify: `.github/workflows/ci.yml` (new job `frontend-build`)
- Modify: `scripts/check_dist.py` already requires every file in `static/` (Task 3) — verify with a local `uv build`.

`package.json`:

```json
{
  "name": "pgsd-web-frontend",
  "private": true,
  "scripts": { "build": "node build.mjs" },
  "dependencies": { "react": "18.3.1", "react-dom": "18.3.1" },
  "devDependencies": { "esbuild": "0.24.0" }
}
```

`build.mjs`:

```js
import { build } from 'esbuild';
import { copyFileSync } from 'node:fs';

await build({
  entryPoints: ['src/main.jsx'],
  bundle: true,
  minify: true,
  format: 'iife',
  jsx: 'automatic',
  target: ['es2020'],
  define: { 'process.env.NODE_ENV': '"production"' },
  legalComments: 'none',
  outfile: '../static/app.js',
});
copyFileSync('src/theme.css', '../static/theme.css');
```

`index.html` (no inline script — CSP):

```html
<!doctype html>
<html lang="en" data-theme="mocha">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1440" />
<title>pgschemadiff</title>
<link rel="stylesheet" href="/static/theme.css" />
<link rel="stylesheet" href="/static/fonts.css" />
</head>
<body>
<div id="root"></div>
<script src="/static/app.js"></script>
</body>
</html>
```

`static/fonts.css` (hand-written, committed) declares `@font-face` for the four weights from `/static/fonts/*.woff2`. `theme.css` already names `'JetBrains Mono'`; delete its Google Fonts `@import` if it has one.

`api.js`:

```js
async function call(method, path, body) {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
  });
  const data = response.status === 204 ? null : await response.json();
  if (!response.ok) throw new Error((data && data.error) || `HTTP ${response.status}`);
  return data;
}
export const api = {
  get: (path) => call('GET', path),
  post: (path, body = {}) => call('POST', path, body),
};
export function streamRun(runId, onEvent) {
  const source = new EventSource(`/api/apply/${encodeURIComponent(runId)}/events`);
  source.onmessage = (message) => {
    const payload = JSON.parse(message.data);
    onEvent(payload);
    if (payload.type === 'done') source.close();
  };
  return () => source.close();
}
```

`router.js`:

```js
import { useEffect, useState } from 'react';

export const VIEWS = ['connection', 'overview', 'diff', 'migration', 'apply', 'history', 'settings'];

export function parseLocation(loc = window.location) {
  const parts = loc.pathname.split('/').filter(Boolean).map(decodeURIComponent);
  const view = VIEWS.includes(parts[0]) ? parts[0] : 'overview';
  const params = new URLSearchParams(loc.search);
  return { view, id: parts[1] || null, mode: params.get('mode') || 'side' };
}
export function navigate(view, id = null, mode = null) {
  let path = `/${view}${id ? `/${encodeURIComponent(id)}` : ''}`;
  if (mode) path += `?mode=${encodeURIComponent(mode)}`;
  if (path !== window.location.pathname + window.location.search) {
    window.history.pushState(null, '', path);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }
}
export function useRoute() {
  const [route, setRoute] = useState(parseLocation);
  useEffect(() => {
    const onPop = () => setRoute(parseLocation());
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  return route;
}
```

`/` redirect: in `main.jsx`, if `location.pathname === '/'` call `history.replaceState(null, '', '/overview')` before rendering.

`main.jsx` (shell for this task): `createRoot(document.getElementById('root')).render(<App />)` with a placeholder `App` that renders the `.terminal` frame and the current route name — replaced in Task 9.

CI job (append to `ci.yml`):

```yaml
  frontend-build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: "22"
      - run: npm ci
        working-directory: src/presentation/web/frontend
      - run: npm run build
        working-directory: src/presentation/web/frontend
      - run: git diff --exit-code -- src/presentation/web/static
```

Fonts: download JetBrains Mono 2.304 from the official GitHub release (`https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip`), take `fonts/webfonts/JetBrainsMono-{Regular,Medium,SemiBold,Bold}.woff2` and `OFL.txt`. **Ask the owner before downloading** (state file, source, size); unzip into a fresh scratch directory, copy only those five files.

- [x] **Step 1:** create files; `npm install` in `src/presentation/web/frontend` (commits `package-lock.json`); `npm run build`.
- [x] **Step 2:** add a test to `tests/unit/web/test_security.py`: with the real `static_dir`, authed `GET /static/app.js` → 200 `application/javascript`; `GET /static/fonts/JetBrainsMono-Regular.woff2` → 200.
- [x] **Step 3:** `uv build -o <scratch>/dist && uv run python scripts/check_dist.py <scratch>/dist` → passes and the wheel has `presentation/web/static/app.js` but no `presentation/web/frontend/`.
- [x] **Step 4:** run `uv run pgsd web --no-open` against a local profile, open the printed URL in the browser pane: shell renders, no console errors, no external network requests.
- [x] **Step 5: Gate + commit** `feat(web): frontend toolchain, static shell, self-hosted font`.

---

### Task 9: Chrome, store, routing, command bar

**Files:**
- Create: `src/presentation/web/frontend/src/app.jsx`, `store.js`, `chrome.jsx`, `modals.jsx`
- Modify: `src/presentation/web/frontend/src/main.jsx`
- Rebuild: `src/presentation/web/static/app.js`

**Port rules (apply to every JSX file ported from the reference):**
1. Copy the reference component verbatim, then add ES imports (`import { useState, useEffect, useMemo, useRef } from 'react'`) and `export` the components used elsewhere.
2. Replace every `window.DATA.*` / module-level mock constant read with props from the store.
3. Keep class names and DOM structure; inline `style` objects stay.
4. Delete code for hidden panels only when it has no data source; wrap the rest in `caps.<flag> && …`.
5. Text that the reference hard-codes but the TUI shows from data (counts, names, timestamps) comes from data. Text with no data source is removed, not invented.

**`store.js`** — one `useReducer` store:

```js
export const initialState = {
  profiles: null, selected: null, configPath: '',
  comparison: null, diff: null, migration: null, bundle: null,
  run: null, runEvents: [], history: null, settings: null,
  busy: {}, status: '', error: '',
};
export function reducer(state, action) {
  switch (action.type) {
    case 'set': return { ...state, ...action.patch };
    case 'busy': return { ...state, busy: { ...state.busy, [action.key]: action.on } };
    case 'event': return { ...state, runEvents: [...state.runEvents, action.payload] };
    case 'profileChanged': return { ...state, comparison: null, diff: null, migration: null,
                                    bundle: null, run: null, runEvents: [], history: null };
    default: return state;
  }
}
```

and an `actions(dispatch)` helper with one async function per API call (`loadProfiles`, `selectProfile(name)`, `testProfile(name)`, `compare()`, `loadComparison()`, `loadDiff(id)`, `generate(maxRisk)`, `writeBundle(dir)`, `loadBundle(path)`, `startApply(opts)`, `cancelRun(id)`, `loadHistory()`, `loadSettings()`), each toggling `busy[key]` and putting `error.message` into `state.error`.

**`chrome.jsx`** ports `Header`, `StatusGlyph`, `TreeBadges`, `TreeNode`, `Sidebar`, `Statusbar`, `Cmdbar` from `docs/ui-design/reference/chrome.jsx`:
- `Header`: profile name and `source → target` database names from `state.selected` / `state.profiles`; theme toggle stays.
- `Sidebar`: tree from `comparison.tree` (`schema → groups → objects`); object click → `navigate('diff', object.delta_ids[0])`; empty state text `"Test connections to load objects"` (TUI text) when no comparison.
- `Statusbar`: mode, view, selected object (from route), change count from `comparison.counts`.
- `Cmdbar`: unchanged behaviour; commands map: `q`→hint only, `help`/`?`→help modal, `set bg=`/`set theme=`, `apply`→`navigate('apply')`, `overview|o`, `diff [text]`→ first `comparison.changes` whose `qualified_name` includes text → `navigate('diff', id)`, `migration|m`, `history|h`, `settings|config`, `conn|connection`; anything else → `E492: not an editor command: …`. `rollback` is removed (no executable rollback).
- Titlebar text: `pgschemadiff — ${profile} — ${sourceDb} → ${targetDb} — ${cols}×${rows}` where `cols = Math.floor(window.innerWidth / charWidth)`, `rows = Math.floor(window.innerHeight / lineHeight)`, `charWidth` measured once from a hidden `<span>` of 10 `M` in the mono font; recompute on `resize`.

**`modals.jsx`**: `Modal`, `HelpModal` from the reference; `ConfirmApplyModal({ bundle, target, onConfirm, onClose })` built with `Modal`: shows target `host/database`, unit count, overall risk; checkbox "approve destructive changes" rendered only when `bundle.has_destructive`, confirm button disabled until ticked; confirm disabled when `bundle.has_blocked`.

**`app.jsx`**: `App` from `docs/ui-design/reference/app.jsx`, with:
- `view`, `diffKey` replaced by `useRoute()`; tab clicks and chords call `navigate`.
- Theme from `localStorage` (`try { localStorage.getItem('pgsd-theme') } catch { }`), default `mocha`.
- Tab counts from data: overview = `comparison.changes.length`, diff = same, history = `history.runs.length`; the apply dot only while a run is unfinished.
- The right-hand `+a ~m -d` summary uses `comparison.counts` (`added`, `modified`, `dropped`, `blocked` — label `!n blocked`, not "conflict": the backend has no conflict concept).
- `AiModal` and `onAi` props removed (capability `ai_review` false).
- On mount: `loadProfiles`, `loadComparison`, `loadSettings`.

- [x] **Step 1:** port; `npm run build`.
- [x] **Step 2:** run `pgsd web` on a local profile; in the browser pane check: chords `gc go gd gm ga gh gs`, `gT`, `:diff <name>`, `?`, `Esc`; Back/Forward follow navigation; reload on `/diff/<id>?mode=tree` restores view and mode; no console errors. Successful `:diff` navigation could not be verified because live comparison failed on the Windows Psycopg ProactorEventLoop incompatibility; see `task-9-report.md`.
- [x] **Step 3: Gate + commit** `feat(web): app chrome, routing, store and command bar`.

---

### Task 10: Connection, Overview, Diff views

**Files:**
- Create: `src/presentation/web/frontend/src/views/connection.jsx`, `overview.jsx`, `diff.jsx`
- Rebuild `app.js`

Source: `docs/ui-design/reference/views-a.jsx`. Field mapping (left = reference, right = data):

**ConnectionView**
| Reference | Web |
|---|---|
| `ConnectionCard` rows `connection/host/database/schemas/role/ssl` | `display`, `host`, `database`, `profile.schemas.join(', ')`, `user`; `ssl` row removed |
| `Stat` version/latency/tables, chips size/online/extra tables | removed except an `online`/`failed` chip after **test both** (`POST /profiles/{name}/test`) |
| buttons `test both`, `save profile` | `test both` (calls test, then nothing else); **compare** button (primary) calls `compare()` then `navigate('overview')`; `save profile` removed (profiles are read-only, as in the TUI) |
| Compare options panel (9 mock rows) | rows with data only: `Include schemas` = `profile.schemas`, `Mode` = `profile.mode`, `Ignore patterns` = `profile.ignore_patterns` or `none`; panel subtitle `read-only` |
| Saved profiles table | `profiles` rows: name, `source.database → target.database`, `current` marker / `switch` chip → `selectProfile`; columns `Last used`, `Owner`, `Default` removed; panel subtitle = `configPath` |

**OverviewView**
| Reference | Web |
|---|---|
| crumb `acme_prod → acme_staging · generated …` | `source_name → target_name` |
| buttons `AI review`, `re-diff`, `generate migration` | `re-diff` → `compare()`; `generate migration` → `navigate('migration')`; `AI review` removed |
| stat cards add/mod/del/conflict | `counts.added/modified/dropped/blocked` (label `blocked`); the `delta` sub-lines removed |
| op filter `all CREATE ALTER DROP CONFLICT` | `all` + ops present in `changes` |
| risk filter `all low medium high conflict` | `all` + `safe warning dangerous destructive blocked` |
| table columns checkbox, #, op, kind, object, detail, risk, deps | `#`=`delta_id`, op, kind, object=`qualified_name`, detail=`reason`, risk chip (`safe`→green, `warning`→warn, `dangerous`/`destructive`→del, `blocked`→conflict class); checkbox and deps columns removed (`delta_selection`, `dependency_graph` false) |
| AI review panel, Dependency graph panel | removed (grid becomes one column) |
| row click | `navigate('diff', delta_id)` |
| empty state | `"No comparison yet. Select a profile and compare schemas."` with link to `/connection` |

**DiffView** (data from `GET /api/diff/{id}` on route change)
| Reference | Web |
|---|---|
| mode toggle side/inline/tree (min-width fix from design chat) | same; click → `navigate('diff', id, mode)` |
| jump chips | `all_ids`, active = current; prev/next from `neighbours` |
| side-by-side panes | `side.source` / `side.target`: header `SOURCE · <source_name> · definitions` / `TARGET · …`; rows rendered as indented `label: value` lines; `null` → `absent` |
| inline diff | `inline` lines; `+ ` green, `- ` red, others plain |
| tree diff | `tree` rows indented by depth |
| forward SQL panel | `forward_sql` lines through the reference `hl()` highlighter; `null` → `"Generate a plan to preview SQL"` |
| rollback panel | text `"Rollback SQL is not generated"` (TUI text) |
| AI hints | removed |
| no comparison / unknown id | `"No comparison available. Compare schemas to inspect a delta."` / `"Unknown delta ID: <id>"` + list of IDs |

- [x] **Step 1:** port the three views; wire into `app.jsx`; `npm run build`.
- [x] **Step 2:** browser pane against a real profile with at least one create, alter and drop: each panel shows data, filters work, row click opens the diff, the three modes render, deep link to an unknown ID shows the not-found state. Compare side by side with `docs/ui-design/reference/pgschemadiff.html` (Mocha and Latte) and fix spacing differences.
- [x] **Step 3: Gate + commit** `feat(web): connection, overview and diff views`.

---

### Task 11: Migration, Apply, History, Settings views

**Files:**
- Create: `src/presentation/web/frontend/src/views/migration.jsx`, `apply.jsx`, `history.jsx`, `settings.jsx`
- Rebuild `app.js`

Source: `docs/ui-design/reference/views-b.jsx`.

**MigrationView**
- Toolbar: max-risk select (`safe`…`destructive`, default `warning`, as the TUI), **generate** → `generate(maxRisk)`; output-dir text input + **save bundle** → `writeBundle(dir)`; **apply** → `navigate('apply')` enabled once a bundle is written.
- Forward/rollback tabs: forward = `migration.up_sql` (numbered lines, `hl()`), rollback = `migration.down_sql` with the tab label `Rollback notes — not executable` (TUI text).
- Execution plan panel = `units` (index, max risk, transactional, delta IDs, statement count). Lock-estimate table and duration column removed (`lock_estimates` false); the TUI's `"N/A — no lock/row-count estimator."` line is not shown (hidden, not "N/A").
- Status line under the toolbar: `migration.written_path` or `"Bundle not saved."`; `line_count lines · bytes bytes · sha256:<sha>`.
- `SettingRow` toggles and AI button removed.

**ApplyView**
- On mount: if `written_path` and no `bundle`, `loadBundle()`; show bundle id/slug/risk/units or the message `"Save a bundle in Migration before applying."`.
- Options panel: lock timeout (ms, default 5000) and statement timeout (ms, default 0) number inputs.
- Buttons: **dry run** → `startApply({dry_run: true, approve_destructive: false, …})`; **apply now** → opens `ConfirmApplyModal` → on confirm `startApply({dry_run: false, approve_destructive: checkbox, …})` and `navigate('apply', run_id)`; **cancel run** (with `window.confirm`) → `cancelRun`.
- Pre-flight checklist: keep only items backed by data — bundle validated, source-state result (the `status` event message), no BLOCKED units. Replica lag / free space / backup items removed.
- Progress: units done / `unit_count` from `UnitFinished` / `RunStarted` events; per-unit step list from `UnitStarted`/`UnitFinished`/`UnitFailed`.
- Live log (`tail -f` panel): one line per event, `HH:MM:SS` from client receive time + `type` + key fields (`unit_index`, `statement_index`, `delta_id`, `line_range`, `sqlstate`); terminal message highlighted by status.
- Route `/apply/<run_id>`: on mount `streamRun(run_id)` replays from the start (no `Last-Event-ID` on a fresh `EventSource`), so reload shows the full log.
- Pause/continue removed.

**HistoryView**
- Mount: `loadHistory()`; **refresh** button.
- Run list columns: bundle id, started, duration (`finished_at - started_at`), status chip (`running/applied/failed/cancelled` → existing chip classes); first run selected.
- Detail + unit timeline from `units` (index, status, transactional, started/finished, failed statement, error class, sqlstate).
- `rollback` actions removed; status message from the API when empty or failing.

**SettingsView**
- Read-only rows: theme (with the existing toggle — the only editable item), diff mode default `side`, lock timeout default 5000 ms, statement timeout default 0 ms, profile config path, selected profile summary (`name: source.display → target.display`).
- Keymap, fonts, AI/telemetry and `config.toml` preview panels removed (`editable_settings` false).

- [x] **Step 1:** port the four views; `npm run build`.
- [x] **Step 2:** browser pane, real local PG: generate → save to a scratch dir → apply view → dry run (status + `dry-run-passed`) → apply now with confirm → live log streams to `done`; reload `/apply/<run_id>` mid-run shows the full log; cancel during a run ends with the cancelled message; history lists the run; settings shows the config path. Mocha and Latte.
- [x] **Step 3: Gate + commit** `feat(web): migration, apply, history and settings views`.

---

### Task 12: Integration test on PG18

**Files:**
- Create: `tests/integration/test_web_flow.py`

Use the existing integration fixtures (`tests/integration/conftest.py` — session-scoped PG18 container per ADR-0010). Build two databases (source with one extra table + one extra column, target empty of them), a profile pointing at them, `build_app(create_tui_dependencies(profile_yaml), ServerConfig(token="t", port=8000))`, `TestClient` with token exchange, then:

1. `POST /api/profiles/<name>/select`, `POST /api/compare` → `counts.added >= 1`.
2. `POST /api/migration {"max_risk": "warning"}` → `units` non-empty.
3. `POST /api/migration/write {"output_dir": tmp_path}` → path exists.
4. `POST /api/apply/bundle {}` → `has_blocked` false.
5. `POST /api/apply {dry_run: true, …}` → SSE ends with `dry-run-passed`.
6. `POST /api/apply {dry_run: false, approve_destructive: false, lock_timeout_ms: 5000, statement_timeout_ms: 0}` → SSE ends with `"status":"applied"`.
7. `GET /api/history` → first run `applied`.
8. `POST /api/compare` → `changes == []`.

Mark `@pytest.mark.integration`.

- [x] **Step 1:** write the test. **Step 2:** `uv run pytest tests/integration/test_web_flow.py --collect-only -q` locally (Docker not available locally — CI runs it). **Step 3: Gate + commit** `test(web): PG18 end-to-end web flow`.

---

### Task 13: Docs, task tracking, visual check, full gate

**Files:**
- Modify: `docs/ui-design.md` (new section "Web adapter": same contract, same hidden-panel list, URL table, security model summary)
- Modify: `README.md`, user guide under `docs/guide/` (new page `web.md`: install `pgschemadiff[web]`, `pgsd web`, token URL, `--port`, `--no-open`, rebuilding the frontend)
- Modify: `docs/TASKS.md` (Phase 6 table with P6-WEB-01), `docs/ROADMAP.md` (Phase 6 row), spec status line

- [x] **Step 1:** write docs.
- [x] **Step 2:** visual check: `pgsd web` on a real database next to `docs/ui-design/reference/pgschemadiff.html`, all seven views, Mocha and Latte; record differences that remain (and why) in `REVIEW.md`.
- [x] **Step 3: Full gate** — `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/ tests/`, `uv run lint-imports` (7 contracts KEPT), `uv run pytest -m "not integration and not benchmark" -q`, `uv run pytest tests/integration --collect-only -q`, `npm ci && npm run build && git diff --exit-code -- src/presentation/web/static` in `src/presentation/web/frontend`, `uv build` + `scripts/check_dist.py`. Paste the tails in the report.
- [x] **Step 4: Commit** `docs: P6-WEB-01 web UI guide, ui-design web section, Phase 6 tracking`.
