# P6-WEB-02 — Web Profile CRUD and Ignore Globs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add profile create/edit/delete to the web Connection view and make profile `ignore_patterns` filter schema diffs with approved glob semantics.

**Architecture:** Extend the existing `IgnoreRules` pipeline, pass profile patterns through the shared comparison callable, and keep web-only profile-filter support behind the existing profile-support check so TUI behavior does not change. Add atomic YAML persistence and API routes, then connect them to profile-specific frontend actions and a reusable modal built on the existing accessible `Modal`.

**Tech Stack:** Python 3.13, Pydantic, Starlette, PyYAML, pytest, React 18.3.1, Node test runner, esbuild 0.24.0.

**Spec:** `docs/specs/2026-10-29-p6-web-02-profile-crud-design.md`

## Global Constraints

- Bind the web server to `127.0.0.1`; use existing same-origin and launch-token protections.
- Never include passwords, full DSNs, Pydantic input values, or stack traces in API responses.
- Profile mutations return `409` while apply is running; API remains authoritative even when UI buttons are disabled.
- Active-profile edits preserve selection but invalidate comparison and downstream migration/apply state; active-profile deletes clear selection and that state.
- `ignore_patterns` match each delta object's short name case-insensitively with `fnmatchcase` on `casefold()` values; rename checks old and new names; no parent/child cascade.
- Only `schema-only` compare is supported. Profile glob filtering is enabled in the web flow; TUI continues rejecting profile filters, and direct CLI exact-ignore behavior stays unchanged.
- Persist YAML through a same-directory temporary file and `os.replace`; update session only after persistence succeeds.
- Do not add frontend or Python dependencies.
- Preserve pre-existing worktree changes. Stage only files belonging to each task; do not revert `REVIEW.md`, the existing P6-WEB-01 plan, `.superpowers/brainstorm/`, or other already-modified files.

## File Map

| File | Responsibility |
|---|---|
| `src/application/diff/ignore.py` | Extend `IgnoreRules` with short-name globs while preserving exact-object and attribute rules. |
| `tests/unit/application/diff/test_ignore.py` | Unit tests for case-insensitive matching, rename names, and no cascade. |
| `src/presentation/composition.py` | Type the compare callable's optional `ignore` argument and forward it to schema comparison. |
| `src/presentation/workflow.py` | Build profile ignore rules; keep profile filters opt-in for web support. |
| `tests/unit/presentation/test_workflow.py`, `tests/unit/presentation/test_composition.py` | Verify profile rule forwarding, mode guard, and dependency wiring. |
| `src/infrastructure/config/yaml_loader.py` | Write profile YAML atomically. |
| `tests/infrastructure/test_yaml_loader.py` | Verify atomic save and failure preservation. |
| `src/presentation/web/api.py` | Add validated profile CRUD routes and update `WebSession` after successful persistence. |
| `tests/unit/web/test_api.py` | Verify CRUD, validation, secrets, busy guards, and session invalidation. |
| `src/presentation/web/frontend/src/api.js` | Add `PUT`/`DELETE` and preserve safe field-error metadata. |
| `src/presentation/web/frontend/src/store.js` | Add profile mutation actions and update/invalidate client state. |
| `src/presentation/web/frontend/src/app.jsx` | Wire mutation callbacks and derive mutation busy state during apply. |
| `src/presentation/web/frontend/src/views/connection.jsx` | Add profile row actions and control Add/Edit/Delete dialogs. |
| `src/presentation/web/frontend/src/views/profile-modal.jsx` | New Add/Edit form modal, plus named delete-confirmation modal. |
| `src/presentation/web/frontend/src/theme.css` | Style profile form grid, field errors, and narrow-screen stacking. |
| `src/presentation/web/frontend/test/store.test.mjs`, `test/accessibility.test.mjs` | Verify mutation state/error behavior and accessible modal/form markup. |
| `src/presentation/web/static/app.js`, `theme.css` | Generated frontend assets from `npm run build`; inspect existing diffs before staging. |
| `docs/api.md` | Document glob semantics and atomic profile save behavior. |

---

### Task 1: Add short-name glob matching to `IgnoreRules`

**Files:**
- Modify: `src/application/diff/ignore.py`
- Test: `tests/unit/application/diff/test_ignore.py`

**Interface produced:**

```python
IgnoreRules(
    objects=frozenset(),
    attributes=frozenset(),
    name_patterns=("temp_*",),
).apply(deltas) -> DeltaSet
```

`name_patterns` contains raw profile patterns; matching is performed only by
`IgnoreRules.apply`.

- [ ] **Step 1: Add failing tests for case-insensitive short names and no cascade.**

Add tests using existing `_table_ref`, `_column_ref`, and `DeltaSet` helpers:

```python
def test_name_pattern_matches_case_insensitive_short_name_only() -> None:
    table = _table_ref("TEMP_cache")
    table_delta = AlterTableAttrs(target=table, new_owner="app")
    column_delta = SetColumnDefault(
        target=_column_ref(table, "status"), new_default="'active'"
    )

    filtered = IgnoreRules(name_patterns=("temp_*",)).apply(
        DeltaSet.from_iterable((table_delta, column_delta))
    )

    assert tuple(filtered) == (column_delta,)
```

Add a rename test where a pattern matching either `old_name` or `new_name`
filters `RenameColumn`, and a test that an empty `name_patterns` tuple leaves
the exact same deltas and order. Include `RenameTable` as well as a child
column in coverage.

- [ ] **Step 2: Run the focused test and confirm it fails on the missing interface.**

Run: `uv run pytest tests/unit/application/diff/test_ignore.py -q`

Expected: the new tests fail because `IgnoreRules` has no `name_patterns` field.

- [ ] **Step 3: Implement the minimum matcher in `ignore.py`.**

Add `name_patterns: tuple[str, ...] = ()`, import `fnmatchcase`, `RenameTable`,
and use each delta's `target.qname.name`, plus both names for rename deltas.
Normalize both pattern and name with `.casefold()`. Keep existing exact-target
filtering first and attribute filtering unchanged. A matched name drops only
that delta; do not inspect `target.parent`.

- [ ] **Step 4: Run ignore-rule and diff tests.**

Run: `uv run pytest tests/unit/application/diff/test_ignore.py tests/unit/application/diff/test_engine.py tests/unit/application/diff/test_compare_schemas.py -q`

Expected: all pass; direct exact-object and attribute-ignore cases remain unchanged.

- [ ] **Step 5: Commit Task 1.**

```bash
git add src/application/diff/ignore.py tests/unit/application/diff/test_ignore.py
git commit -m "feat(diff): add profile name glob ignores"
```

---

### Task 2: Pass profile globs into web schema comparison

**Files:**
- Modify: `src/presentation/composition.py`
- Modify: `src/presentation/workflow.py`
- Modify: `src/presentation/web/api.py`
- Test: `tests/unit/presentation/test_workflow.py`
- Test: `tests/unit/presentation/test_composition.py`
- Test: `tests/unit/web/test_api.py`
- Update affected compare stubs in: `tests/unit/test_tui.py`, `tests/unit/presentation/test_tui_connection.py`, and any other tests constructing `TuiDependencies(compare=...)`

**Interfaces produced:**

```python
class CompareCallable(Protocol):
    def __call__(
        self,
        source_conninfo: str,
        target_conninfo: str,
        schemas: list[str] | None = None,
        *,
        ignore: IgnoreRules | None = None,
    ) -> Awaitable[SchemaComparisonResult]: ...

async def compare_conninfo(
    source_conninfo: str,
    target_conninfo: str,
    schemas: list[str] | None = None,
    *,
    ignore: IgnoreRules | None = None,
    renames: RenameAnnotations | None = None,
    on_phase: Callable[[str], None] | None = None,
) -> SchemaComparisonResult: ...

def check_profile_supported(
    profile: Profile, *, allow_ignore_patterns: bool = False
) -> None: ...
```

- [ ] **Step 1: Add a failing workflow test proving profile patterns reach the compare dependency.**

Use a three-argument fake for the existing no-pattern case and a keyword-aware
fake for the pattern case. Assert `ignore.name_patterns == ("temp_*",)` and
that the returned source/target snapshots retain profile direction.

- [ ] **Step 2: Run the workflow test and confirm it fails.**

Run: `uv run pytest tests/unit/presentation/test_workflow.py -q`

Expected: filtered profile currently fails `check_profile_supported` with
`unsupported profile filters` or the fake dependency receives no ignore rules.

- [ ] **Step 3: Extend `CompareCallable` and `compare_conninfo`.**

Replace the three-positional-argument alias in `composition.py` with a
`Protocol` accepting optional keyword-only `ignore`. Add the same optional
keyword to `compare_conninfo` and pass it to
`compare_schemas_with_snapshots(..., ignore=ignore)`. Existing direct callers
omit it and retain current behavior.

- [ ] **Step 4: Wire profile rules and keep TUI's filter guard.**

In `workflow.compare_profile`, create
`IgnoreRules(name_patterns=tuple(profile.ignore_patterns))` when patterns are
present and pass it as keyword-only `ignore` to `deps.compare`; omit the keyword
when the profile has no patterns to preserve existing three-argument fakes.
Keep
`check_profile_supported(profile)` rejecting filters by default; add the
keyword-only `allow_ignore_patterns` option and have only the web compare route
pass `True`. The mode check always rejects values other than `schema-only`.
Update typed fake compare functions to accept the optional keyword where they
implement `CompareCallable`.

- [ ] **Step 5: Replace the web API unsupported-filter test with an acceptance test.**

Update `test_compare_returns_workflow_error_for_unsupported_profile` so the
unsupported case uses `mode="data-only"`. Add a web compare test with
`ignore_patterns=["temp_*"]` whose fake workflow returns a comparison; expect
HTTP 200. Keep a TUI workflow test proving filters remain rejected by default.

- [ ] **Step 6: Run focused comparison/workflow/API tests.**

Run: `uv run pytest tests/unit/presentation/test_workflow.py tests/unit/presentation/test_composition.py tests/unit/presentation/test_tui_connection.py tests/unit/web/test_api.py tests/unit/test_tui.py -q`

Expected: all pass, including existing no-filter compare callers.

- [ ] **Step 7: Commit Task 2.**

```bash
git add src/presentation/composition.py src/presentation/workflow.py src/presentation/web/api.py tests/unit/presentation/test_workflow.py tests/unit/presentation/test_composition.py tests/unit/presentation/test_tui_connection.py tests/unit/web/test_api.py tests/unit/test_tui.py
git commit -m "feat(web): apply profile ignore patterns"
```

---

### Task 3: Make profile YAML saves atomic

**Files:**
- Modify: `src/infrastructure/config/yaml_loader.py`
- Test: `tests/infrastructure/test_yaml_loader.py`

- [ ] **Step 1: Add a failing replacement-failure test.**

Create an existing YAML file with a known profile, import `os` in the test and
monkeypatch `os.replace` to raise `OSError`, call `ProfileLoader.save` with a different
profile, and assert the original file still loads unchanged. Also assert no
temporary sibling file remains.

- [ ] **Step 2: Run the focused test and confirm it fails.**

Run: `uv run pytest tests/infrastructure/test_yaml_loader.py -q`

Expected: the current direct write overwrites the original; the assertion that
the original content remains unchanged fails.

- [ ] **Step 3: Write through a closed same-directory temporary file.**

Serialize with the existing `yaml.safe_dump` options to a uniquely named temp
file in `config_path.parent`. Close it before `os.replace` (required on Windows).
Call `os.replace(temp_path, config_path)`, and unlink the temp in `finally` if
it still exists. Preserve parent-directory creation and the public `save`
signature.

- [ ] **Step 4: Run all profile-loader tests.**

Run: `uv run pytest tests/infrastructure/test_yaml_loader.py tests/test_yaml_loader.py -q`

Expected: round-trip, Unicode, parent-directory, and failure-preservation tests pass.

- [ ] **Step 5: Commit Task 3.**

```bash
git add src/infrastructure/config/yaml_loader.py tests/infrastructure/test_yaml_loader.py
git commit -m "fix(config): save profiles atomically"
```

---

### Task 4: Add profile CRUD API and session updates

**Files:**
- Modify: `src/presentation/web/api.py`
- Test: `tests/unit/web/test_api.py`

**Routes produced:**

```text
POST   /api/profiles
PUT    /api/profiles/{name}
DELETE /api/profiles/{name}
```

Each async handler calls synchronous persistence with
`await asyncio.to_thread(ctx.deps.profile_loader.save, next_profiles)` and only
updates `WebSession` after that call succeeds.

- [ ] **Step 1: Extend `FakeProfileLoader` and add failing API tests.**

Add `save(profiles)` to `FakeProfileLoader`; store the new list only after a
successful call and allow a configured save error. Cover create, update/rename,
delete, missing and ambiguous path names, case-insensitive duplicate names,
invalid port/mode/name field errors, blank-password preservation, clear-password
for both connections, active/inactive invalidation, and apply-busy `409`.
Inject a save failure and assert both loader data and session remain unchanged.
Assert a deliberately invalid password value never appears in error JSON.

- [ ] **Step 2: Run API tests and confirm the new endpoints fail.**

Run: `uv run pytest tests/unit/web/test_api.py -q`

Expected: new endpoint requests return `404` until routes are registered.

- [ ] **Step 3: Add request parsing and safe validation responses.**

Validate body shape, trim name, enforce casefold uniqueness, enforce `type(port)
is int` and `1 <= port <= 65535`, and require `mode == "schema-only"`. Convert
Pydantic validation locations to dotted field paths and include only `loc` and
`msg` in `field_errors`; never serialize raw `ValidationError.errors()` because
it can include password input. Return `400` validation, `404` missing, `409`
duplicate/ambiguous/busy, and generic `500` save errors.

- [ ] **Step 4: Implement create/update/delete with persistence before session mutation.**

Load current profiles, reject all mutations while `"apply" in session.active`,
build the next ordered list, and call `profile_loader.save(next_profiles)` before
changing `session.profiles`. For update, match the exact old name and reject
multiple exact matches; exclude that profile from casefold duplicate checks.
Use blank password plus `clear_password=False` to reuse the old secret; a true
clear flag writes an empty string. Create appends; update preserves list index;
delete removes the entry.

- [ ] **Step 5: Invalidate only the affected selected profile after successful save.**

When updating the selected profile, set it to the updated model and clear
`session.comparison` plus `session.clear_migration()`. When deleting the selected
profile, call `session.select_profile(None)`. Inactive-profile changes preserve
the current selection and derived state. Return `profiles_json(session,
_config_path(ctx))` so password redaction remains centralized.

- [ ] **Step 6: Run API and serialization tests.**

Run: `uv run pytest tests/unit/web/test_api.py tests/unit/web/test_serialize.py tests/unit/web/test_api_apply.py -q`

Expected: all CRUD and existing profile/apply serialization tests pass.

- [ ] **Step 7: Commit Task 4.**

```bash
git add src/presentation/web/api.py tests/unit/web/test_api.py
git commit -m "feat(web): add profile CRUD endpoints"
```

---

### Task 5: Add frontend mutation methods and state actions

**Files:**
- Modify: `src/presentation/web/frontend/src/api.js`
- Modify: `src/presentation/web/frontend/src/store.js`
- Test: `src/presentation/web/frontend/test/store.test.mjs`

- [ ] **Step 1: Add failing store tests for mutations and scoped invalidation.**

Use the existing `globalThis.fetch` replacement pattern. Assert create appends
the returned profile without selecting it; edit of the selected profile updates
selection and clears comparison/diff/migration/bundle/run/history; edit of an
inactive profile preserves those fields; active delete clears selection and
derived state. Add an API validation response with
`{"error":"Invalid profile.","field_errors":{"source.port":"Out of range."}}`
and assert the mutation action returns both fields without altering profile
state.

- [ ] **Step 2: Run `store.test.mjs` and confirm the new tests fail.**

Run: `npm test -- --test-name-pattern="profile mutation"`

Expected: mutation API methods/actions are missing.

- [ ] **Step 3: Add `put`/`delete` and preserve safe API error metadata.**

In `api.js`, add `put(path, body)` and `delete(path)` using the existing `call`
function. On non-OK JSON responses, throw an `Error` whose `message` is the
server's `error`, and attach `fieldErrors = data.field_errors || {}` and
`status = response.status` without copying request input into the error.

- [ ] **Step 4: Add profile mutation actions and reducer behavior.**

Add profile-specific create/update/delete actions that dispatch a profile
mutation busy key, call the corresponding API method with
`encodeURIComponent(oldName)`, and return `{ ok: true }` or
`{ ok: false, error, fieldErrors }`. Dispatch one reducer action containing the
redacted response, operation, and old name. The reducer compares the old name
with `state.selected?.name` before clearing derived state; inactive edits do not
clear it. Leave the generic `request` path unchanged for existing actions.

Produced action signatures:

```javascript
createProfile(payload)
updateProfile(oldName, payload)
deleteProfile(name)
// Promise result: { ok: true } | { ok: false, error, fieldErrors }
```

- [ ] **Step 5: Run all frontend store tests.**

Run: `npm test -- --test-name-pattern="profileChanged|profile mutation|loadProfiles|compare clears"`

Expected: old action state behavior and new mutation behavior pass.

- [ ] **Step 6: Commit Task 5.**

```bash
git add src/presentation/web/frontend/src/api.js src/presentation/web/frontend/src/store.js src/presentation/web/frontend/test/store.test.mjs
git commit -m "feat(web): add profile mutation actions"
```

---

### Task 6: Build Add/Edit/Delete profile modals in Connection view

**Files:**
- Create: `src/presentation/web/frontend/src/views/profile-modal.jsx`
- Modify: `src/presentation/web/frontend/src/views/connection.jsx`
- Modify: `src/presentation/web/frontend/src/app.jsx`
- Modify: `src/presentation/web/frontend/src/theme.css`
- Test: `src/presentation/web/frontend/test/accessibility.test.mjs`
- Test: `src/presentation/web/frontend/test/app.test.mjs`

`ProfileModal` receives `{ profile, fieldErrors, busy, onSave, onClose }` and
calls `onSave(payload)`. `ConnectionView` receives `onCreateProfile(payload)`,
`onUpdateProfile(oldName, payload)`, and `onDeleteProfile(name)`.

- [ ] **Step 1: Add failing markup tests for profile controls and modal fields.**

Render `ConnectionView` and assert Add/Edit/Delete buttons have accessible
names, each row retains a `.chip.profile-switch`, and active switch remains
disabled. Render `ProfileModal` with a profile and field errors; assert dialog
semantics, labeled source/target fields, empty password inputs, clear-password
checkboxes, per-field error text, and failed submission leaving the dialog open
without discarding submitted values. Exercise submit with `onSave` returning
`{ ok: false, error, fieldErrors }`; assert `onClose` was not called.

- [ ] **Step 2: Run the focused frontend tests and confirm they fail.**

Run: `npm test -- --test-name-pattern="profile (CRUD|form|switches)"`

Expected: Add/Edit/Delete controls and `ProfileModal` do not exist yet.

- [ ] **Step 3: Implement `ProfileModal` using the existing `Modal`.**

Initialize inputs from the profile without password values. Use native labels,
`type="number" min="1" max="65535" step="1"` for ports, textareas for
schemas/patterns, and the `schema-only` mode option. For legacy unsupported mode,
show its current value and require explicit selection of `schema-only` before
save. Serialize textareas to trimmed non-empty string arrays. Keep the modal
open and form state intact when the mutation result is not `{ ok: true }`; only
close after successful save. Render validation field errors using
`aria-invalid` and associated error IDs.

- [ ] **Step 4: Add row actions and delete confirmation in `ConnectionView`.**

Add Add, Edit, and Delete buttons to Saved profiles. Use `ProfileModal` for
create/update, and the existing `Modal` for a confirmation naming the profile.
Do not change switch styling or selection callbacks. Disable CRUD controls when
`busy.profileMutation` or an apply run is active.

- [ ] **Step 5: Wire actions and apply-busy state from `App`.**

Pass create/update/delete callbacks to `ConnectionView`. Derive the apply guard
from `state.run && !state.run.finished` as well as the active mutation busy key;
the API still performs the authoritative apply guard. Keep global API errors
and modal field errors from obscuring one another.

- [ ] **Step 6: Add responsive styles and run frontend checks.**

Use a two-column source/target form grid at desktop widths and one column at
the existing narrow-screen breakpoint. Keep the modal body scrollable and
avoid altering unrelated tokens. Run:

```bash
npm test
npm run build
```

Expected: all frontend tests pass and `src/presentation/web/static/app.js` plus
`theme.css` regenerate from the current frontend sources.

- [ ] **Step 7: Commit Task 6 without staging unrelated worktree changes.**

Inspect `git status` and generated-asset diffs first. Stage only the feature
source/test files and generated assets whose diff belongs to this feature.

```bash
git add src/presentation/web/frontend/src/app.jsx src/presentation/web/frontend/src/views/connection.jsx src/presentation/web/frontend/src/views/profile-modal.jsx src/presentation/web/frontend/src/theme.css src/presentation/web/frontend/test/accessibility.test.mjs src/presentation/web/frontend/test/app.test.mjs src/presentation/web/static/app.js src/presentation/web/static/theme.css
git commit -m "feat(web): add profile management modal"
```

---

### Task 7: Document behavior and run complete verification

**Files:**
- Modify: `docs/api.md`
- Verify: all Task 1–6 files and generated static assets.

- [ ] **Step 1: Update the profile documentation.**

Document `ignore_patterns` as case-insensitive shell globs over each object's
short name, matching rename old/new names and not cascading to parent/children.
Clarify that web profile comparison supports `schema-only` only. Update
`ProfileLoader.save` documentation to describe sibling-temp plus atomic replace.

- [ ] **Step 2: Run targeted backend tests.**

Run:

```bash
uv run pytest tests/unit/application/diff/test_ignore.py tests/unit/presentation/test_workflow.py tests/unit/presentation/test_composition.py tests/infrastructure/test_yaml_loader.py tests/unit/web/test_api.py tests/unit/web/test_serialize.py tests/unit/web/test_api_apply.py -q
```

Expected: all pass without a live PostgreSQL server.

- [ ] **Step 3: Run frontend tests and regenerate assets.**

Run from `src/presentation/web/frontend/`:

```bash
npm test
npm run build
```

Expected: test runner reports zero failures; build exits 0.

- [ ] **Step 4: Run repository quality gates.**

Run from repository root:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src/ tests/
uv run lint-imports
uv run pytest tests/unit -q
git diff --check
```

Expected: every command exits 0. Inspect `git status` and `git diff` to ensure
no unrelated existing changes were staged or overwritten.

- [ ] **Step 5: Commit the documentation update.**

```bash
git add docs/api.md
git commit -m "docs(web): document profile glob behavior"
```

## Plan Self-Review

- **Spec coverage:** CRUD UX/API, full fields, password semantics, validation,
  redaction, atomic persistence, active-state invalidation, apply guard, glob
  semantics, modal accessibility, generated assets, and non-goals map to Tasks
  1–7.
- **Scope:** Data-only/full compare is excluded. Profile globs are enabled only
  in web comparison; TUI's existing profile-filter rejection and direct CLI
  exact-ignore behavior remain unchanged.
- **No placeholders:** Each task names files, test commands, expected outcomes,
  concrete interfaces, and commit boundaries.
- **Existing changes:** The plan explicitly protects the currently modified
  review, plan, frontend/static files, and brainstorm artifacts.
