# Code Review — `init` commit (9e831f5)

Reviewed: 2026-05-24  
Scope: all files in the `init` commit

---

## P0 — Critical (app cannot run)

### 1. Package structure does not exist

`pyproject.toml` declares:
```toml
[tool.hatch.build.targets.wheel]
packages = ["src/pgschemadiff"]
```

There is no `src/pgschemadiff/` directory. All source files (`app.py`, `home.py`, `yaml_loader.py`, etc.) are committed flat at the repo root. The README documents the intended layered layout (`src/pgschemadiff/domain/`, `infrastructure/`, `presentation/`) but that layout was never created.

**Impact:** `pip install -e .` or `uv sync` installs nothing. Every import in every file fails with `ModuleNotFoundError`.

**Fix:** Create the directory tree described in README and move files into it, or change `pyproject.toml` to point at the root package.

---

### 2. All inter-module imports reference non-existent packages

Every file uses package-relative imports that assume the intended `src/` layout:

| File | Import | Problem |
|------|--------|---------|
| `__main__.py:9` | `from pgschemadiff.presentation.app import PgSchemaDiffApp` | no such package |
| `app.py:9` | `from pgschemadiff.infrastructure.config.yaml_loader import ProfileLoader` | no such package |
| `app.py:10` | `from pgschemadiff.presentation.screens.home import HomeScreen` | no such package |
| `home.py:11` | `from pgschemadiff.domain.models import Profile` | no such package |
| `home.py:12` | `from pgschemadiff.presentation.widgets.confirm_dialog import ConfirmDialog` | no such package |
| `home.py:13` | `from pgschemadiff.presentation.widgets.profile_item import ProfileListItem` | no such package |
| `profile_detail.py:9` | `from pgschemadiff.domain.models import Profile` | no such package |
| `profile_item.py:9` | `from pgschemadiff.domain.models import Profile` | no such package |
| `yaml_loader.py:9` | `from pgschemadiff.domain.models import Profile` | no such package |

Also, there are no `__init__.py` files anywhere, so even if the directories existed, `domain.models` would not expose `Profile` as `from pgschemadiff.domain.models import Profile` without a `models/__init__.py` re-exporting it.

---

### 3. `confirm_dialog.py` is missing entirely

`home.py:12` imports:
```python
from pgschemadiff.presentation.widgets.confirm_dialog import ConfirmDialog
```

`confirm_dialog.py` does not exist anywhere in the repository. `action_delete_profile` (home.py:122–150) calls `self.app.push_screen(ConfirmDialog(...))` — this code path crashes with `ImportError` on startup before the app even launches.

---

### 4. `profiles.yaml` is at repo root but config resolver never finds it

`__main__.py:23` looks for the config at `./config/profiles.yaml` (the local dev path). The sample `profiles.yaml` was committed to the repo root, not to `config/profiles.yaml`. Running the app from the repo root will silently start with zero profiles unless `$PGSCHEMADIFF_CONFIG` is set.

---

## P1 — Hidden bugs

### 5. Delete-by-name can silently corrupt list state

`home.py:133`:
```python
self._profiles = [p for p in self._profiles if p.name != profile.name]
lv.remove_items([idx])
```

`Profile.name` is not unique (no uniqueness constraint on the model or at load time). If two profiles share a name, `_profiles` loses both but `lv` only removes one DOM item. After this, `self._profiles[new_idx]` retrieves a different profile than what the highlighted list item shows — silent data corruption.

**Fix:** Key deletions by object identity (`p is not profile`) or enforce unique names at load time.

---

### 6. `lv.index` and `_profiles` indices can diverge

`home.py:136–139`:
```python
new_idx = min(idx, len(self._profiles) - 1)
lv.index = new_idx
self._render_detail(self._profiles[new_idx])
```

`lv.index` is set *after* `lv.remove_items([idx])`. If Textual asynchronously shifts focus during `remove_items`, `lv.index` may already have changed by the time `new_idx` is set. The subsequent `self._render_detail(self._profiles[new_idx])` could then display the wrong profile. This is a race between the ListView's internal state update and the manual index assignment.

---

## P2 — Maintainability / code duplication

### 7. `profile_detail.py` is dead code that fully duplicates `home.py`

The README itself says `profile_detail.py` is "(unused — đã inline vào HomeScreen)". The 67-line `ProfileDetail.compose()` + `_render()` is a word-for-word copy of the inline detail pane in `HomeScreen`. Any rendering change now requires updating two files.

**Options:** Either delete `profile_detail.py` and commit to the inlined approach, or restore `ProfileDetail` as the canonical widget and have `HomeScreen` use it.

---

### 8. `_render_detail` (home.py) and `ProfileDetail._render` (profile_detail.py) are identical

Line-for-line duplicates:

- `home.py:64–91` — `HomeScreen._render_detail()`
- `profile_detail.py:39–67` — `ProfileDetail._render()`

Both do the same Rich-markup string building for source/target/schemas/ignore/mode. A one-character bug fix in one is silently missed in the other.

---

## P3 — Design / validation gaps

### 9. `Profile.mode` has no type constraint

```python
mode: str = "schema-only"
```

`mode` should be `Literal["schema-only", "data-only", "full"]` (or an `Enum`). Currently any string is accepted silently; a typo at YAML level passes Pydantic validation and will only fail when something downstream tries to act on the mode value.

---

### 10. No error handling in `ProfileLoader.load()`

`yaml_loader.py:29`:
```python
return [Profile.model_validate(p) for p in data["profiles"]]
```

A malformed entry raises `pydantic.ValidationError` and crashes the app before the TUI starts. The user sees a raw Python traceback instead of a friendly message. A try/except per profile with a warning (or skip) would be more resilient.

---

## P4 — Security notes

### 11. DSN string contains plaintext password

`profile.py:28–29`:
```python
def dsn(self) -> str:
    pwd = f":{self.password}" if self.password else ""
    return f"postgresql://{self.user}{pwd}@{self.host}:{self.port}/{self.database}"
```

The `dsn()` return value, if ever logged or included in an exception message, leaks the password. `display()` correctly redacts it. Ensure `dsn()` output is never written to logs, tracebacks, or error notifications. Consider using a `SecretStr` field for `password` and constructing the DSN in a way that psycopg accepts keyword arguments rather than a DSN URL.

---

## P5 — Minor / style

### 12. Dead CSS selectors in `styles.tcss`

`.field-label`, `.field-value`, `.field-value-muted` (styles.tcss:97–106) are defined but never applied. The rendering uses inline Rich markup (`[#6c7086]…[/]`) inside single `Static` widgets rather than separate label/value DOM nodes. These selectors are unreachable and will never match anything.

---

## Summary table

| # | Severity | Category | File | Short description |
|---|----------|----------|------|-------------------|
| 1 | P0 | Structure | `pyproject.toml` | `src/pgschemadiff/` package doesn't exist |
| 2 | P0 | Structure | all `.py` files | All inter-module imports reference missing packages |
| 3 | P0 | Missing file | `home.py:12` | `confirm_dialog.py` not committed — ImportError on startup |
| 4 | P0 | Config | `__main__.py:23` | Sample `profiles.yaml` not at expected `config/` path |
| 5 | P1 | Bug | `home.py:133` | Delete-by-name removes all duplicate-named profiles from model |
| 6 | P1 | Bug | `home.py:136` | ListView index / `_profiles` index can diverge after delete |
| 7 | P2 | Duplication | `profile_detail.py` | Entire file is dead — logic inlined in `HomeScreen` |
| 8 | P2 | Duplication | `home.py`, `profile_detail.py` | `_render_detail` / `_render` are identical |
| 9 | P3 | Validation | `profile.py:42` | `mode` field accepts any string — should be `Literal` |
| 10 | P3 | Error handling | `yaml_loader.py:29` | No per-profile error handling — bad YAML crashes app |
| 11 | P4 | Security | `profile.py:28` | `dsn()` returns plaintext password in URL |
| 12 | P5 | Style | `styles.tcss:97` | Dead CSS selectors never matched by any widget |


## P6-WEB-01 visual verification (2026-10-28; initial status)

- The web adapter and its seven views are implemented, but the required Step 2
  live check against a real PostgreSQL database was not completed. Prior Task 10
  and Task 11 reports record Psycopg failing on Windows with
  `Psycopg cannot use the 'ProactorEventLoop' to run in async mode.` This was
  not bypassed; no live compare, migration, apply, or history behavior is
  claimed.
- All-seven-view visual parity in both Mocha and Latte against
  `docs/ui-design/reference/pgschemadiff.html` also remains unverified. Earlier
  fixture inspection is not a substitute for the specified direct theme/reference
  comparison. Use a supported environment with real PostgreSQL to complete it.
- Known inherited findings from Task 10 remain: low-contrast text, missing main
  landmark, Sidebar “changes only” label, and horizontal overflow at narrow
  viewport. These were outside Task 13 scope and are not claimed fixed.

## P6-WEB-01 visual acceptance update (2026-10-29)

This supersedes the initial visual-verification status above. Compared the app
with `docs/ui-design/reference/pgschemadiff.html` side by side at 1440×900 in
Mocha and Latte. All seven views were reviewed: Connection, Overview, Diff,
Migration, Apply, History, and Settings. The live app used WSL and isolated
PostgreSQL 18.6 source/target fixtures; no Windows Psycopg event-loop workaround
was used.

### Verified differences

- **Connection:** the web view shows the selected profile, connection details,
  and read-only compare options. The reference mock additionally shows database
  stats, status chips, and editable-looking options; those are not web features.
- **Overview:** the fixture has 10 changes versus 25 in the reference mock.
  The web view omits the mock AI-review and dependency-graph panels. `DROP` plus
  `destructive` filters showed 2/10 rows; resetting both filters restored 10/10.
- **Diff:** live fixture definitions and DDL differ from the mock sample. The
  web view provides side, inline, and tree modes, but omits mock AI/copy/accept/
  skip controls. Unknown ID `not-a-delta` displayed an “Unknown delta ID” state
  with valid delta navigation buttons; the page remained usable.
- **Migration:** the web view rendered the actual 49-line, 3-unit bundle and
  non-executable rollback notes. The reference uses a mock 97-line script and
  side execution-plan/lock-estimate panels; lock estimates are intentionally
  omitted by the web adapter.
- **Apply:** the web view showed the validated fixture bundle, options, and
  pre-flight status. The reference shows richer mock checklist data.
- **History:** the web view showed the real applied run and its three units;
  the reference shows nine mock runs and a timeline.
- **Settings:** the web view exposes the documented read-only settings subset
  and theme toggle; reference-only editor, typography, AI, and telemetry panels
  are intentionally absent.
- Shared profile labels, counts, and schema-tree contents differ because the
  reference is a fixed demo while the app shows the live fixture.

### Remaining interaction findings

- The earlier apply run completed successfully with three units; reload after
  completion restored its event log. Mid-run reload was not tested.
- Cancel on the completed run returned HTTP 409, `Run has finished.` Mid-run
  cancellation remains unverified because the fixture run completed in 0s.
- Post-apply re-diff failed with HTTP 400, `Could not compare database schemas.`
  Direct WSL reproduction identified `DiffError: Unsupported column position
  change for "public"."full_name"`: `customers.full_name` is position 3 in the
  source fixture and position 4 in the migrated target (PostgreSQL appends the
  added column). The comparison therefore remains at the pre-apply 10/10 result;
  zero-change re-diff is not verified.
- A fresh bundle was generated and saved only under the isolated temporary
  `/tmp/pgsd-visual/latte-acceptance` directory to review the validated Apply
  state. No second apply was run.

The post-apply column-order comparison failure is a functional follow-up, not a
visual mismatch. Task 10 browser acceptance remains open for Overview row-click
navigation and any spacing fixes; this pass records differences without changing
the UI. Task 11 browser acceptance remains incomplete for mid-run reload and
cancellation.

## Resolution update (2026-12-15)

- **Post-apply re-diff:** fixed. The column comparator ignores physical column
  position (`a8746af`), and schema fingerprints exclude column order
  (`8c77da5`), so a mid-table `ADD COLUMN` re-diffs empty and passes the
  post-apply verification. Verified on PostgreSQL 18.
- **Windows Psycopg event loop:** fixed in `96a8ac2`. CLI, TUI, and web run on
  a selector event loop; verified against PostgreSQL 18 from Windows, and the
  CI unit job now includes a Windows runner.
- **Branch review (2026-12-15):** profile mutations re-read `profiles.yaml`
  before saving, connectivity checks time out after 5 s, blank Apply timeouts
  use defaults, invalid profile entries are named in the load error, the web
  run registry keeps the 20 most recent finished runs, and the token redirect
  cannot leave the site. The legacy prototype modules and duplicate legacy
  tests were deleted. `Profile.mode` stays a plain string: load-time rejection
  would block every profile, so unsupported modes are still refused at compare.
- Still open: Task 10 Overview row-click navigation and Task 11 mid-run reload
  and cancel browser acceptance (closed below).

## Phase 6 browser acceptance (2026-12-15)

Live run in the built-in browser against PostgreSQL 18 with a profile holding a
create, an alter (`varchar(50)` to `text`), and a drop:

- Overview row click opens `/diff/<id>`; side, inline, and tree modes render;
  an unknown delta ID shows the not-found state.
- Generate (max risk destructive), save to a directory, dry run (source state
  match), and apply with destructive approval stream to `RunFinished applied`.
- With the target table locked by another session, reloading
  `/apply/<run_id>` mid-run reconnects to the running run; **cancel run** ends
  with the cancelled message. A completed run's reload replays the full log.
- History lists the applied run and units; Settings shows the config path and
  no password; re-compare after apply reports zero changes.

Bugs found and fixed in this pass:

- Inline and tree diff read the profile source snapshot as the current
  database, so `before`/`after` were swapped and inline showed
  `+ data_type: 'text'` instead of `'character varying(50)' → 'text'` (TUI and
  web; the test fixtures used the CLI convention and hid it).
- Side-by-side panes labelled nested-object rows `ref: absent`.
- Pages and `/static` assets had no `Cache-Control`, so a browser kept running
  stale JavaScript after an upgrade; they now send `no-cache`.

Not covered: the Browser pane auto-dismisses `window.confirm()`, so the cancel
confirmation was accepted by stubbing `window.confirm`. Inherited accessibility
findings (low contrast, missing main landmark, narrow-viewport overflow) remain.
