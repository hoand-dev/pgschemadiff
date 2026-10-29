# P6-WEB-02 — Web profile CRUD and ignore globs

**Status:** Pending user review
**Date:** 2026-10-29
**Related design:** `docs/specs/2026-10-27-p6-web-ui-design.md`
**Related implementation plan:** `docs/plans/2026-10-27-p6-web-01-implementation-plan.md`

## Goal

Manage saved connection profiles from the web UI, and make each profile's
`ignore_patterns` work when the web app compares schemas. Keep profile secrets
private, preserve existing web-session behavior, and avoid partial YAML writes.

## Approved decisions

| Area | Decision |
|---|---|
| Profile editor | Add and Edit use a modal; Delete requires confirmation. |
| Profile fields | Name, source and target connection details, schemas, ignore patterns, and mode. |
| Password edit | Blank preserves existing password; a separate checkbox clears it. |
| Compare scope | Glob ignores for schema diff; `schema-only` only. Data-only/full comparison is out of scope. |
| Glob semantics | Match short object names case-insensitively; do not cascade to child/parent objects. Renames match either old or new short name. |
| Switch action | Keep existing `.chip` styling; active profile remains disabled. |
| Persistence | Write a temporary sibling YAML file, then atomically replace the config. |

## UX and form behavior

The existing Saved profiles table gains **Add**, **Edit**, and **Delete** actions.
The existing **switch** behavior remains unchanged. Creating a profile does not
select it automatically.

Add and Edit share one modal containing:

- Profile name.
- Source and target host, port, database, user, and password controls.
- Included schemas and ignored object-name patterns, one value per line.
- Mode, limited to `schema-only` in this feature.

New profiles default to port `5432` on both connections, schemas `public`, no
ignore patterns, and mode `schema-only`; password defaults to empty.
Source and target sections sit side by side on wide screens and stack on narrow
screens. Empty lines in the schemas and patterns inputs are ignored; surrounding
whitespace is trimmed. Empty `schemas` retains existing workflow semantics.

Edit never pre-fills password inputs. An empty password keeps the stored secret;
the corresponding clear-password checkbox removes it. On create, an empty
password stores an empty secret. Passwords are never returned by profile API
responses.

Delete confirmation identifies the profile by name. Cancel performs no request.
All profile mutations are blocked while an apply is running. If the active
profile is edited (including renamed), keep it selected and invalidate its
comparison and downstream migration/apply artifacts. If it is deleted, clear
selection and all comparison/migration/apply state. Changes to an inactive
profile do not invalidate the active profile's work.

## Validation and error handling

- Trim profile names; reject empty names and case-insensitive duplicates. An
  edit may retain its own current name.
- Validate request types through the existing `Profile` and `ConnectionInfo`
  models. Require integer ports in the range 1–65535.
- Accept only `schema-only` for create/update. `data-only` and `full` remain
  unsupported. If an existing profile has an unsupported mode, show its current
  value in the mode control and require an explicit selection of `schema-only`
  before save; never convert it silently.
- Parse schemas and ignore patterns from line-separated values, trimming each
  and dropping blank lines. Glob syntax follows Python shell-style matching;
  unmatched wildcard characters are treated as literals by the matcher.
- Return normal API errors as `{"error": "..."}`. Validation responses also
  include `field_errors`, a map from form-field path (for example,
  `source.port`) to a message. Use `400` for invalid input, `404` for a missing
  profile, `409` for duplicate/ambiguous names or busy apply, and `500` with a
  generic save error for persistence failures. Show field errors beside inputs;
  show non-field/network/write errors in a form-level message.
- Keep the modal and entered values after any failed save. Disable duplicate
  submission while saving. Use the existing busy response (`409`) for profile
  mutations while apply runs.
- Do not change selected profile or session state until YAML persistence
  succeeds. On persistence failure, leave the original file intact and report
  the error without closing the form.

## API and persistence

Keep `GET /api/profiles` and profile selection routes. Add:

| Method | Route | Behavior |
|---|---|---|
| `POST` | `/api/profiles` | Validate and create a profile. |
| `PUT` | `/api/profiles/{name}` | Update the named profile; payload may rename it. |
| `DELETE` | `/api/profiles/{name}` | Delete the named profile. |

Mutations return the updated redacted profile/session view used by the frontend.
Use existing same-origin and launch-token protections. Return `404` for a missing
profile, `409` for duplicate/ambiguous names or a busy apply, and validation
details for invalid form data. The path name identifies the exact stored name;
if legacy YAML has more than one exact match, update/delete fail with `409`
rather than mutating an arbitrary entry.

Create and update bodies contain `name`, `source`, `target`, `schemas`,
`ignore_patterns`, and `mode`. Each connection contains `host`, `port`,
`database`, `user`, and `password`; update additionally accepts a separate
`clear_password` boolean inside each connection. The update route's `{name}` is
the existing name; the body name may rename it. Preserve list order on update,
append on create, and remove the deleted entry.

For update, each connection's clear-password flag is separate from its password
value. When the password is blank and clear is false, reuse the stored secret;
when clear is true, store an empty string. Strip these UI/API-only flags before
constructing `ConnectionInfo`.

`ProfileLoader.save` serializes to a uniquely named temporary file in the
configuration directory and uses `os.replace` to install it. Remove the temp
file on failure. In-memory profile/session state changes only after replacement
has succeeded.

## Ignore-pattern behavior

Use each pattern against the short name of an object reference, not its
schema-qualified name. Matching is case-insensitive: compare `casefold()` values
with `fnmatchcase`, so `temp_*` matches `TEMP_CACHE` in any schema. Patterns
apply to each delta's own object; they do not implicitly ignore its parent or
children. For rename deltas, test both old and new short names.

Integrate patterns in the existing diff ignore path so CLI/TUI exact-object and
attribute-ignore behavior remains unchanged. Empty patterns preserve current
comparison output. Apply filtering before dependency ordering so ignored deltas
do not remain in the ordered result.

The web workflow passes the profile patterns to schema comparison and stops
rejecting non-empty `ignore_patterns`. It continues rejecting unsupported modes.

## Tests and acceptance

Backend tests cover:

- Profile create/update/rename/delete, missing and duplicate names, port/mode
  validation, and field-error response shape.
- Password redaction, blank-password preservation, and explicit clearing for
  both source and target.
- Active versus inactive profile edits/deletes, downstream state invalidation,
  and mutation rejection while apply is running.
- Atomic save success and replacement failure: original YAML remains valid and
  session state does not change.
- Glob matching for wildcard/case behavior, all object kinds, old/new rename
  names, no parent/child cascade, and unchanged behavior with no patterns.

Frontend tests cover the modal's accessible semantics, Add/Edit field rendering,
password clear controls, inline field errors, retained values after failed save,
delete confirmation, busy-state disabling, and unchanged active `.chip` switch
behavior.

Acceptance gates: targeted backend tests, full frontend tests, frontend build,
`ruff`, `mypy`, import-linter, and the full Python unit suite. No live database
is required for CRUD or glob tests.

## Non-goals

- Data-only or full row-data comparison.
- Editing profiles outside the web UI or changing the YAML format.
- Automatic profile switching after create.
- Cascading an ignore pattern from a table/schema to dependent objects.
- Changing existing TUI/CLI exact ignore-rule semantics.
