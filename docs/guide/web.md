# Web UI guide

The optional web adapter provides browser access to the same application
workflows as the TUI. It binds to `127.0.0.1`; it is not a remotely hosted
service.

## Install and launch

Install the web extra in the environment that provides `pgsd`:

```bash
pip install 'pgschemadiff[web]'
pgsd web
```

The command prints a tokenized local URL and opens it unless disabled. Keep
the URL private: its one-time token establishes the browser session.

```bash
pgsd web                       # --port 0 (default) selects a free port
pgsd web --port 8765
pgsd web --config PATH          # use a specific profiles.yaml
pgsd web --no-open
pgsd web --port 8765 --no-open
```

The default `--port 0` asks the operating system to choose a free port; the
printed URL contains the actual port. `--config PATH` selects profile
configuration. The server remains loopback-only; no host-binding option is
provided. Profiles and PostgreSQL connection configuration follow the same
conventions as the TUI.

Creating, editing, or deleting a profile re-reads `profiles.yaml` first, so
edits made outside the web UI are kept, then rewrites the whole file. YAML
comments and custom key order are not preserved. A blank lock or statement
timeout on the Apply view uses the default shown in Settings.

## Views and limits

The UI includes Connection, Overview, Diff, Migration, Apply, History, and
Settings. Diff URLs accept `/diff/<delta_id>?mode=side`, `inline`, or `tree`.
Panels requiring unavailable data or unsupported actions remain hidden; see
[UI design contract](../ui-design.md#12-web-adapter) and the shared hidden-panel
contract in [§10](../ui-design.md#10-implementation-tasks-phase-4).

Applying requires a saved migration bundle. Use **Dry run** to validate it, or
choose **Apply now** and confirm in the confirmation modal. When the bundle
contains destructive changes, explicitly check the destructive-approval box;
apply remains unavailable for a bundle containing BLOCKED changes. The `:apply`
command only navigates to the Apply view; it does not start a database write.

## Rebuild frontend assets

Frontend source lives in `src/presentation/web/frontend`; committed bundled
assets live in `src/presentation/web/static` and are included in distributions.
For frontend development, use Node.js and run:

```bash
cd src/presentation/web/frontend
npm ci
npm test
npm run build
```

Commit the generated static bundle with frontend changes. End users do not need
Node.js.
