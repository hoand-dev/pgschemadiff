"""The Textual application class — ``PgsdApp``.

Implements the vim-style chord dispatcher, theme cycling, command palette,
and screen composition described in ``docs/ui-design.md``.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from textual.app import App
from textual.binding import Binding
from textual.message import Message
from textual.widgets import Button, ContentSwitcher, DataTable, Input

from application.migration.generate import assess_deltas
from application.sql_emit.risk import RiskLevel
from presentation import workflow
from presentation.timeouts import parse_timeout
from presentation.tui.screens import (
    ConfirmApplyModal,
    HelpScreen,
    MainScreen,
)
from presentation.tui.session import TuiSession
from presentation.tui.views import (
    ApplyView,
    DiffView,
    MigrationView,
    SettingsView,
)
from presentation.tui.views.apply import ApplyOperationRequested
from presentation.tui.views.connection import (
    ConnectionView,
    ProfileSelected,
    TestBothRequested,
)
from presentation.tui.views.history import (
    HistoryRefreshRequested,
    HistoryRunSelected,
    HistoryView,
)
from presentation.tui.views.migration import (
    GenerateMigrationRequested,
    MigrationBundleWriteFailed,
    MigrationBundleWritten,
    MigrationGenerated,
    MigrationGenerationFailed,
    SaveBundleRequested,
)
from presentation.tui.widgets import (
    Cmdbar,
    HeaderBar,
    Statusbar,
    TabActivated,
    ViewTabs,
)
from presentation.viewdata import qualified_name
from shared.logging import get_logger

if TYPE_CHECKING:
    from textual.events import Key
    from textual.worker import Worker

    from application.diff.compare_schemas import SchemaComparisonResult
    from application.migration.apply import ApplyEvent, ApplyResult
    from application.migration.bundle import ValidatedBundle
    from application.migration.guard import GuardResult
    from application.migration.history import MigrationHistoryRun
    from application.migration.model import MigrationPlan
    from domain.models import Profile
    from presentation.composition import TuiDependencies
    from presentation.tui.views._common import (
        ApplyRequested,
        DiffRequested,
    )
    from presentation.tui.views.apply import (
        CancelApplyRequested,
    )

_VIEW_CHORDS: dict[str, str] = {
    "c": "connection",
    "o": "overview",
    "d": "diff",
    "m": "migration",
    "a": "apply",
    "h": "history",
    "s": "settings",
}

_THEMES: tuple[str, str] = ("catppuccin-mocha", "catppuccin-latte")
_PALETTE_VIEW_COMMANDS: dict[str, str] = {
    "o": "overview",
    "overview": "overview",
    "m": "migration",
    "migration": "migration",
    "h": "history",
    "history": "history",
    "s": "settings",
    "settings": "settings",
}
_LOGGED_COMMANDS: dict[str, str] = {
    "q": "quit",
    "quit": "quit",
    "?": "help",
    "help": "help",
    "set": "set",
    "o": "overview",
    "overview": "overview",
    "d": "diff",
    "diff": "diff",
    "m": "migration",
    "migration": "migration",
    "a": "apply",
    "apply": "apply",
    "h": "history",
    "history": "history",
    "s": "settings",
    "settings": "settings",
    "c": "connection",
    "conn": "connection",
    "connection": "connection",
    "rollback": "rollback",
}


class ProfilesLoaded(Message):
    """Signal that profile state is ready for view refresh."""


class ComparisonCompleted(Message):
    """Signal that a successful comparison is stored in the session."""


class ComparisonFailed(Message):
    """Carry only a fixed, redacted comparison error message."""

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message


class ApplyBundleLoaded(Message):
    """Carry one validated saved bundle back to the UI loop."""

    def __init__(self, path: Path, bundle: ValidatedBundle) -> None:
        super().__init__()
        self.path = path
        self.bundle = bundle


class ApplyBundleLoadFailed(Message):
    """Signal a bundle read or validation error without its exception text."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path


class ApplyEventReceived(Message):
    """Forward one real applier event to the UI loop."""

    def __init__(self, event: ApplyEvent) -> None:
        super().__init__()
        self.event = event


class ApplyOperationFinished(Message):
    """Carry an apply/dry-run result or safe outcome to the UI loop."""

    def __init__(
        self,
        *,
        result: ApplyResult | None = None,
        error_message: str | None = None,
        cancelled: bool = False,
    ) -> None:
        super().__init__()
        self.result = result
        self.error_message = error_message
        self.cancelled = cancelled


class ApplySourceCheckFinished(Message):
    """Carry a pre-apply schema check result back to the UI loop."""

    def __init__(
        self,
        profile: Profile,
        bundle: ValidatedBundle,
        *,
        lock_timeout_ms: int,
        statement_timeout_ms: int,
        dry_run: bool,
        guard_result: GuardResult | None = None,
        error_message: str | None = None,
        cancelled: bool = False,
    ) -> None:
        super().__init__()
        self.profile = profile
        self.bundle = bundle
        self.lock_timeout_ms = lock_timeout_ms
        self.statement_timeout_ms = statement_timeout_ms
        self.dry_run = dry_run
        self.guard_result = guard_result
        self.error_message = error_message
        self.cancelled = cancelled


class HistoryLoadFinished(Message):
    """Carry safe target history back to the UI loop."""

    def __init__(
        self,
        profile_token: int,
        *,
        runs: tuple[MigrationHistoryRun, ...] = (),
        status: str = "",
    ) -> None:
        super().__init__()
        self.profile_token = profile_token
        self.runs = runs
        self.status = status


class PgsdApp(App[None]):
    """The pgschemadiff Textual TUI."""

    TITLE = "pgschemadiff"
    SUB_TITLE = "schema diff & migration"

    # Start in vim "normal" mode: nothing grabs the keyboard, so chord keys
    # (g…, Z…, space…) reach ``on_key``.  Focus is taken explicitly — ``:`` for
    # the command bar, ``/`` for the sidebar search.
    AUTO_FOCUS = None

    BINDINGS = [  # noqa: RUF012 — base class types this as a mutable list
        Binding("escape", "leave_mode", "leave mode"),
        Binding("question_mark", "open_help", "help"),
        Binding("colon", "enter_command", "command"),
        Binding("ctrl+b", "toggle_sidebar", "toggle sidebar"),
        Binding("ctrl+t", "test_both", "test both", show=False),
    ]

    CSS = """
    Screen { background: $background; }
    """

    def __init__(self, *, dependencies: TuiDependencies | None = None) -> None:
        super().__init__()
        self.dependencies = dependencies
        self.session = TuiSession()
        self._profile_load_error = False
        self._comparison_worker: Worker[None] | None = None
        self._migration_generation_worker: Worker[None] | None = None
        self._bundle_load_worker: Worker[None] | None = None
        self._bundle_load_path: Path | None = None
        self._apply_worker: Worker[None] | None = None
        self._history_worker: Worker[None] | None = None
        self._history_io_lock = asyncio.Lock()
        self._pending_apply_request: tuple[Profile, ValidatedBundle, int, int] | None = None
        self._palette_dry_run_pending = False
        self._mode = "normal"
        self._chord: str | None = None
        self._active_view = "overview"
        self._pgsd_logger = get_logger("pgsd.tui")

    # ------------------------------------------------------------------ life-cycle

    def get_default_screen(self) -> MainScreen:
        # Make MainScreen the base of the screen stack so ``app.query_one(...)``
        # reaches its children without going through a pushed-on-top layer.
        return MainScreen()

    def on_mount(self) -> None:
        self.theme = _THEMES[0]
        self.call_after_refresh(self._initialize_connection)

    def _initialize_connection(self) -> None:
        if self.dependencies is None:
            self._refresh_connection(status="No profile loader configured.")
            return
        self._refresh_connection(status="Loading profiles…")
        self.run_worker(
            self._load_profiles(),
            name="profile-load",
            group="profile-load",
            exclusive=True,
        )

    async def _load_profiles(self) -> None:
        dependencies = self.dependencies
        if dependencies is None:
            return
        try:
            profiles = await workflow.load_profiles(dependencies)
        except workflow.WorkflowError:
            self.session.set_profiles([])
            self._profile_load_error = True
        else:
            self.session.set_profiles(profiles)
            self._profile_load_error = False
        self.post_message(ProfilesLoaded())

    def _profile_path(self) -> Path | None:
        if self.dependencies is None:
            return None
        return self.dependencies.profile_loader.config_path

    def _refresh_connection(self, *, status: str | None = None) -> None:
        self.query_one("#connection", ConnectionView).update_session(
            self.session,
            profiles_path=self._profile_path(),
            status=status,
        )

    def _refresh_settings_view(self) -> None:
        self.query_one("#settings", SettingsView).update_from_session(
            self.session,
            theme=self.theme,
            diff_mode=self.query_one("#diff", DiffView).mode,
            profile_path=self._profile_path(),
        )

    def _refresh_history_view(self) -> None:
        self.query_one("#history", HistoryView).update_from_session(self.session)

    def _cancel_history_worker(self) -> None:
        if self._history_worker is not None:
            self._history_worker.cancel()
            self._history_worker = None

    def _start_history_load(self) -> None:
        if self.session.apply_operation == "apply":
            self.session.history_status = "History refresh after apply."
            self._refresh_history_view()
            return

        profile = self.session.selected_profile
        dependencies = self.dependencies
        if profile is None:
            self._cancel_history_worker()
            self.session.clear_history()
            self.session.history_status = workflow.MSG_NO_PROFILE
            self._refresh_history_view()
            return
        if dependencies is None:
            self.session.history_runs = ()
            self.session.history_status = workflow.MSG_HISTORY_FAILED
            self._refresh_history_view()
            return

        self._cancel_history_worker()
        self.session.history_status = "Loading migration history…"
        self._refresh_history_view()
        self._history_worker = self.run_worker(
            self._read_history(profile, id(profile), dependencies),
            name="migration-history",
            # Own group: an exclusive shared read group would cancel a running comparison.
            group="history-read",
            exclusive=True,
        )

    async def _read_history(
        self,
        profile: Profile,
        profile_token: int,
        dependencies: TuiDependencies,
    ) -> None:
        if self.session.apply_operation == "apply":
            self.post_message(
                HistoryLoadFinished(
                    profile_token,
                    status="History refresh after apply.",
                )
            )
            return
        try:
            runs = await workflow.read_history(dependencies, profile, self._history_io_lock)
        except workflow.WorkflowError as error:
            self.post_message(HistoryLoadFinished(profile_token, status=str(error)))
        else:
            self.post_message(HistoryLoadFinished(profile_token, runs=runs))

    def on_history_load_finished(self, message: HistoryLoadFinished) -> None:
        profile = self.session.selected_profile
        if profile is None or id(profile) != message.profile_token:
            return
        self._history_worker = None
        self.session.history_runs = message.runs
        self.session.history_status = message.status or (
            workflow.MSG_HISTORY_EMPTY if not message.runs else ""
        )
        if self.session.selected_history_bundle_id is None and message.runs:
            self.session.selected_history_bundle_id = message.runs[0].bundle_id
        self._refresh_history_view()
        message.stop()

    def on_history_refresh_requested(self, message: HistoryRefreshRequested) -> None:
        self._start_history_load()
        message.stop()

    def on_history_run_selected(self, message: HistoryRunSelected) -> None:
        if any(run.bundle_id == message.bundle_id for run in self.session.history_runs):
            self.session.selected_history_bundle_id = message.bundle_id
            self._refresh_history_view()
        message.stop()

    def _start_test_both(self) -> None:
        if self.session.apply_operation in {"dry-run", "apply"}:
            return
        profile = self.session.selected_profile
        if self.dependencies is None:
            self._refresh_connection(status="No profile loader configured.")
            return
        if profile is None:
            self._refresh_connection(status=workflow.MSG_NO_PROFILE)
            return
        try:
            workflow.check_profile_supported(profile)
        except workflow.WorkflowError as error:
            self._report_comparison_error(str(error))
            return

        self._invalidate_migration()
        self._cancel_history_worker()
        self._refresh_connection(status="Testing connections…")
        self._comparison_worker = self.run_worker(
            self._compare_profile(profile),
            name="compare-profile",
            group="database-read",
            exclusive=True,
        )

    async def _compare_profile(self, profile: Profile) -> None:
        dependencies = self.dependencies
        if dependencies is None:
            return
        try:
            comparison = await workflow.compare_profile(dependencies, profile)
        except workflow.WorkflowError as error:
            if self.session.selected_profile == profile:
                self.post_message(ComparisonFailed(str(error)))
            return
        if self.session.selected_profile != profile:
            return
        self.session.last_comparison = comparison
        self.post_message(ComparisonCompleted())

    def _report_comparison_error(self, message: str) -> None:
        self._refresh_connection(status=message)
        self.notify(message, severity="error")

    def on_profiles_loaded(self, _message: ProfilesLoaded) -> None:
        status = workflow.MSG_PROFILES_FAILED if self._profile_load_error else None
        self._refresh_connection(status=status)
        cast("MainScreen", self.screen_stack[0]).update_from_session(self.session)
        self._refresh_settings_view()

    def on_comparison_completed(self, _message: ComparisonCompleted) -> None:
        self._refresh_connection(status="Comparison complete.")
        cast("MainScreen", self.screen_stack[0]).update_from_session(self.session)
        self._refresh_migration_view()

    def on_comparison_failed(self, message: ComparisonFailed) -> None:
        self._report_comparison_error(message.message)
        cast("MainScreen", self.screen_stack[0]).update_from_session(self.session)
        self._refresh_migration_view()

    def on_profile_selected(self, message: ProfileSelected) -> None:
        if self.session.apply_operation in {"dry-run", "apply"}:
            return
        if not 0 <= message.index < len(self.session.profiles):
            return
        profile = self.session.profiles[message.index]
        if profile == self.session.selected_profile:
            return
        if self._comparison_worker is not None:
            self._comparison_worker.cancel()
            self._comparison_worker = None
        self._cancel_history_worker()
        self._cancel_bundle_load()
        self._cancel_migration_generation()
        self.session.select_profile(profile)
        self._refresh_connection()
        self._refresh_settings_view()
        self._refresh_history_view()
        cast("MainScreen", self.screen_stack[0]).update_from_session(self.session)
        self._refresh_migration_view(status="", busy=False)
        self._refresh_apply_controls()

    def on_test_both_requested(self, _message: TestBothRequested) -> None:
        self._start_test_both()

    def action_test_both(self) -> None:
        self._start_test_both()

    def _cancel_migration_generation(self) -> None:
        if self._migration_generation_worker is not None:
            self._migration_generation_worker.cancel()
            self._migration_generation_worker = None

    def _invalidate_migration(self) -> None:
        self._cancel_bundle_load()
        self._cancel_migration_generation()
        self.session.clear_migration()
        self._refresh_migration_view(status="", busy=False)
        self._refresh_apply_controls()

    def _refresh_migration_view(
        self,
        *,
        status: str | None = None,
        busy: bool | None = None,
    ) -> None:
        view = self.query_one("#migration", MigrationView)
        view.update_from_session(self.session)
        if status is not None:
            view.status = status
        if busy is not None:
            view.busy = busy

    def on_generate_migration_requested(self, message: GenerateMigrationRequested) -> None:
        if self.session.apply_operation in {"dry-run", "apply"}:
            message.stop()
            return
        if not isinstance(message.max_risk, RiskLevel) or message.max_risk is RiskLevel.BLOCKED:
            self._refresh_migration_view(status=workflow.MSG_GENERATE_FAILED, busy=False)
            message.stop()
            return
        comparison = self.session.last_comparison
        if comparison is None:
            self._refresh_migration_view(
                status="Compare schemas before generating a migration.",
                busy=False,
            )
            message.stop()
            return

        self._invalidate_migration()
        self._refresh_migration_view(status="Generating migration…", busy=True)
        self._migration_generation_worker = self.run_worker(
            self._generate_migration(comparison, message.max_risk),
            name="migration-generate",
            group="migration-generate",
            exclusive=True,
        )
        message.stop()

    async def _generate_migration(
        self,
        comparison: SchemaComparisonResult,
        max_risk: RiskLevel,
    ) -> None:
        try:
            plan, bundle = await workflow.generate(
                comparison,
                self.session.selected_profile,
                max_risk,
            )
        except workflow.WorkflowError as error:
            self.post_message(MigrationGenerationFailed(comparison, str(error)))
        else:
            self.post_message(MigrationGenerated(comparison, plan, bundle))

    def on_migration_generated(self, message: MigrationGenerated) -> None:
        if self.session.last_comparison is not message.comparison:
            return
        self.session.migration_plan = message.plan
        self.session.rendered_bundle = message.bundle
        self.session.written_bundle_path = None
        self._refresh_migration_view(status="Migration generated.", busy=False)
        message.stop()

    def on_migration_generation_failed(self, message: MigrationGenerationFailed) -> None:
        if self.session.last_comparison is not message.comparison:
            return
        self._refresh_migration_view(status=message.message, busy=False)
        message.stop()

    def on_save_bundle_requested(self, message: SaveBundleRequested) -> None:
        if self.session.apply_operation in {"dry-run", "apply"}:
            message.stop()
            return
        plan = self.session.migration_plan
        output_dir = message.output_dir.strip()
        if plan is None or not output_dir or self.dependencies is None:
            self._refresh_migration_view(status=workflow.MSG_SAVE_FAILED, busy=False)
            message.stop()
            return
        self._refresh_migration_view(status="Saving migration bundle…", busy=True)
        self.run_worker(
            self._write_migration_bundle(plan, Path(output_dir).expanduser()),
            name="migration-save",
            group="migration-save",
            exclusive=True,
        )
        message.stop()

    async def _write_migration_bundle(self, plan: MigrationPlan, output_dir: Path) -> None:
        dependencies = self.dependencies
        if dependencies is None:
            self.post_message(MigrationBundleWriteFailed(plan))
            return
        try:
            path = await workflow.write_bundle(dependencies, plan, output_dir)
        except workflow.WorkflowError:
            self.post_message(MigrationBundleWriteFailed(plan))
        else:
            self.post_message(MigrationBundleWritten(plan, path))

    def on_migration_bundle_written(self, message: MigrationBundleWritten) -> None:
        if self.session.migration_plan is not message.plan:
            return
        self._cancel_bundle_load()
        self.session.clear_apply()
        self.session.written_bundle_path = message.path
        self._refresh_migration_view(status="Migration bundle saved.", busy=False)
        if self._active_view == "apply":
            self._ensure_apply_bundle_loaded()
        message.stop()

    def on_migration_bundle_write_failed(self, message: MigrationBundleWriteFailed) -> None:
        if self.session.migration_plan is not message.plan:
            return
        self._refresh_migration_view(status=workflow.MSG_SAVE_FAILED, busy=False)
        message.stop()

    # ---------------------------------------------------------------- apply

    def _cancel_bundle_load(self) -> None:
        if self._bundle_load_worker is not None:
            self._bundle_load_worker.cancel()
        self._bundle_load_worker = None
        self._bundle_load_path = None
        self._palette_dry_run_pending = False

    def _ensure_apply_bundle_loaded(self) -> None:
        path = self.session.written_bundle_path
        if path is None:
            self._cancel_bundle_load()
            self.session.clear_apply()
            self.session.apply_status = "Save a bundle in Migration before applying."
            self._refresh_apply_controls()
            return
        if self.session.validated_bundle is not None and self.session.validated_bundle_path == path:
            self._refresh_apply_controls()
            return
        if self._bundle_load_path == path and self._bundle_load_worker is not None:
            return

        self._cancel_bundle_load()
        self.session.validated_bundle = None
        self.session.validated_bundle_path = None
        self.session.apply_operation = "loading"
        self.session.apply_status = "Loading and validating bundle…"
        self._bundle_load_path = path
        self._refresh_apply_controls()
        self._bundle_load_worker = self.run_worker(
            self._load_apply_bundle(path),
            name="apply-bundle-load",
            group="apply-bundle-load",
            exclusive=True,
        )

    async def _load_apply_bundle(self, path: Path) -> None:
        dependencies = self.dependencies
        if dependencies is None:
            self.post_message(ApplyBundleLoadFailed(path))
            return
        try:
            bundle = await workflow.load_bundle_from(dependencies, path)
        except workflow.WorkflowError:
            self.post_message(ApplyBundleLoadFailed(path))
        else:
            self.post_message(ApplyBundleLoaded(path, bundle))

    def on_apply_bundle_loaded(self, message: ApplyBundleLoaded) -> None:
        if self._bundle_load_path != message.path:
            return
        self._bundle_load_worker = None
        self._bundle_load_path = None
        if self.session.written_bundle_path != message.path:
            return
        self.session.validated_bundle = message.bundle
        self.session.validated_bundle_path = message.path
        self.session.apply_operation = None
        self.session.apply_status = "Bundle validated."
        self._refresh_apply_controls()
        if self._palette_dry_run_pending:
            self._palette_dry_run_pending = False
            self._request_palette_dry_run()
        message.stop()

    def on_apply_bundle_load_failed(self, message: ApplyBundleLoadFailed) -> None:
        if self._bundle_load_path != message.path:
            return
        self._bundle_load_worker = None
        self._bundle_load_path = None
        if self.session.written_bundle_path != message.path:
            return
        self.session.validated_bundle = None
        self.session.validated_bundle_path = None
        self.session.apply_operation = None
        self.session.apply_status = workflow.MSG_BUNDLE_FAILED
        self._palette_dry_run_pending = False
        self._refresh_apply_controls()
        message.stop()

    def _request_palette_dry_run(self) -> None:
        if self.session.apply_operation == "loading":
            self._palette_dry_run_pending = True
            return
        if self.session.apply_operation in {"dry-run", "apply"}:
            return
        self.post_message(
            ApplyOperationRequested(
                dry_run=True,
                lock_timeout=self.query_one("#apply-lock-timeout", Input).value.strip(),
                statement_timeout=self.query_one("#apply-statement-timeout", Input).value.strip(),
            )
        )

    def _refresh_apply_controls(self) -> None:
        apply_view = self.query_one("#apply", ApplyView)
        apply_view.update_from_session(self.session)
        busy = self.session.apply_operation in {"loading", "dry-run", "apply"}
        self.query_one("#saved-profiles", DataTable).disabled = busy
        self.query_one("#btn-test-both", Button).disabled = (
            busy or self.session.selected_profile is None
        )
        migration = self.query_one("#migration", MigrationView)
        self.query_one("#mig-generate", Button).disabled = (
            busy or self.session.last_comparison is None or migration.busy
        )
        self.query_one("#mig-save", Button).disabled = (
            busy or self.session.migration_plan is None or migration.busy
        )
        self.query_one("#mig-apply", Button).disabled = (
            busy or self.session.written_bundle_path is None or migration.busy
        )

    def on_apply_operation_requested(self, message: ApplyOperationRequested) -> None:
        if self.session.apply_operation in {"loading", "dry-run", "apply"}:
            message.stop()
            return
        profile = self.session.selected_profile
        bundle = self.session.validated_bundle
        if (
            profile is None
            or bundle is None
            or self.session.validated_bundle_path != self.session.written_bundle_path
        ):
            self.session.apply_status = workflow.MSG_BUNDLE_FAILED
            self._refresh_apply_controls()
            message.stop()
            return

        try:
            lock_timeout_ms = parse_timeout(message.lock_timeout, "--lock-timeout")
            statement_timeout_ms = parse_timeout(
                message.statement_timeout,
                "--statement-timeout",
            )
        except ValueError as error:
            self.session.apply_status = str(error)
            self._refresh_apply_controls()
            message.stop()
            return

        if message.dry_run and workflow.has_blocked_unit(bundle):
            self.session.apply_status = workflow.MSG_BLOCKED_UNIT
            self._refresh_apply_controls()
            message.stop()
            return
        self._start_apply_source_check(
            profile,
            bundle,
            lock_timeout_ms=lock_timeout_ms,
            statement_timeout_ms=statement_timeout_ms,
            dry_run=message.dry_run,
        )
        message.stop()

    def _start_apply_source_check(
        self,
        profile: Profile,
        bundle: ValidatedBundle,
        *,
        lock_timeout_ms: int,
        statement_timeout_ms: int,
        dry_run: bool,
    ) -> None:
        self.session.apply_operation = "loading"
        self.session.apply_status = "Checking target schema state…"
        self._refresh_apply_controls()
        self.run_worker(
            self._run_apply_source_check(
                profile,
                bundle,
                lock_timeout_ms=lock_timeout_ms,
                statement_timeout_ms=statement_timeout_ms,
                dry_run=dry_run,
            ),
            name="apply-source-check",
            group="apply-source-check",
            exclusive=True,
        )

    async def _run_apply_source_check(
        self,
        profile: Profile,
        bundle: ValidatedBundle,
        *,
        lock_timeout_ms: int,
        statement_timeout_ms: int,
        dry_run: bool,
    ) -> None:
        guard_result: GuardResult | None = None
        error_message: str | None = None
        try:
            dependencies = self.dependencies
            if dependencies is None:
                raise workflow.WorkflowError(workflow.MSG_SOURCE_VERIFY_FAILED)
            guard_result = await workflow.verify_target_state(
                dependencies,
                profile,
                bundle,
                dry_run=dry_run,
            )
        except asyncio.CancelledError:
            self.post_message(
                ApplySourceCheckFinished(
                    profile,
                    bundle,
                    lock_timeout_ms=lock_timeout_ms,
                    statement_timeout_ms=statement_timeout_ms,
                    dry_run=dry_run,
                    cancelled=True,
                )
            )
            raise
        except workflow.WorkflowError as error:
            error_message = str(error)

        self.post_message(
            ApplySourceCheckFinished(
                profile,
                bundle,
                lock_timeout_ms=lock_timeout_ms,
                statement_timeout_ms=statement_timeout_ms,
                dry_run=dry_run,
                guard_result=guard_result,
                error_message=error_message,
            )
        )

    def on_apply_source_check_finished(self, message: ApplySourceCheckFinished) -> None:
        self.session.apply_operation = None
        if message.cancelled:
            self.session.apply_status = "Apply cancelled; earlier units remain applied."
            self._refresh_apply_controls()
            return
        if (
            message.profile != self.session.selected_profile
            or message.bundle is not self.session.validated_bundle
            or self.session.validated_bundle_path != self.session.written_bundle_path
        ):
            self.session.apply_status = workflow.MSG_BUNDLE_FAILED
            self._refresh_apply_controls()
            return
        if message.error_message is not None:
            self.session.apply_status = message.error_message
            self._refresh_apply_controls()
            return

        result = message.guard_result
        if result is None:
            self.session.apply_status = workflow.MSG_SOURCE_VERIFY_FAILED
            self._refresh_apply_controls()
            return
        if message.dry_run:
            self.session.apply_status = workflow.source_check_status(result, dry_run=True)
            self._refresh_apply_controls()
            return

        self._pending_apply_request = (
            message.profile,
            message.bundle,
            message.lock_timeout_ms,
            message.statement_timeout_ms,
        )
        self.session.apply_status = workflow.source_check_status(result, dry_run=False)
        self._refresh_apply_controls()
        self.push_screen(
            ConfirmApplyModal(message.profile, message.bundle),
            callback=self._on_apply_confirmation,
        )

    def _on_apply_confirmation(self, confirmed: bool | None) -> None:
        request = self._pending_apply_request
        self._pending_apply_request = None
        if confirmed is not True or request is None:
            return
        profile, bundle, lock_timeout_ms, statement_timeout_ms = request
        if (
            profile != self.session.selected_profile
            or bundle is not self.session.validated_bundle
            or self.session.validated_bundle_path != self.session.written_bundle_path
        ):
            return
        if workflow.has_blocked_unit(bundle):
            self.session.apply_status = workflow.MSG_BLOCKED_UNIT
            self._refresh_apply_controls()
            return
        destructive = workflow.has_destructive_unit(bundle)
        self._start_apply_worker(
            profile,
            bundle,
            lock_timeout_ms=lock_timeout_ms,
            statement_timeout_ms=statement_timeout_ms,
            dry_run=False,
            approve_destructive=destructive,
        )

    def _start_apply_worker(
        self,
        profile: Profile,
        bundle: ValidatedBundle,
        *,
        lock_timeout_ms: int,
        statement_timeout_ms: int,
        dry_run: bool,
        approve_destructive: bool,
    ) -> None:
        if not dry_run:
            self._cancel_history_worker()
            self.session.history_status = "History refresh after apply."
            self._refresh_history_view()
        self.session.apply_events.clear()
        self.session.apply_event_timestamps.clear()
        self.session.apply_result = None
        self.session.apply_operation = "dry-run" if dry_run else "apply"
        self.session.apply_status = (
            "Checking target connectivity…" if dry_run else "Applying migration bundle…"
        )
        self._refresh_apply_controls()
        self._apply_worker = self.run_worker(
            self._run_apply_operation(
                profile,
                bundle,
                lock_timeout_ms=lock_timeout_ms,
                statement_timeout_ms=statement_timeout_ms,
                dry_run=dry_run,
                approve_destructive=approve_destructive,
            ),
            name="apply",
            group="apply",
            exclusive=True,
        )

    async def _run_apply_operation(
        self,
        profile: Profile,
        bundle: ValidatedBundle,
        *,
        lock_timeout_ms: int,
        statement_timeout_ms: int,
        dry_run: bool,
        approve_destructive: bool,
    ) -> None:
        try:
            if dry_run:
                dependencies = self.dependencies
                if dependencies is None:
                    raise RuntimeError
                await workflow.verify_target_state(dependencies, profile, bundle, dry_run=True)
            else:
                dependencies = self.dependencies
                if dependencies is None:
                    raise RuntimeError

                def forward_event(event: ApplyEvent) -> None:
                    self.post_message(ApplyEventReceived(event))

                result = await workflow.run_apply(
                    dependencies,
                    profile,
                    bundle,
                    lock_timeout_ms=lock_timeout_ms,
                    statement_timeout_ms=statement_timeout_ms,
                    approve_destructive=approve_destructive,
                    on_event=forward_event,
                    history_lock=self._history_io_lock,
                )
                self.post_message(ApplyOperationFinished(result=result))
                return
        except asyncio.CancelledError:
            self.post_message(ApplyOperationFinished(cancelled=True))
            raise
        except workflow.ApplyFailed as error:
            self.post_message(
                ApplyOperationFinished(
                    result=error.result,
                    error_message=str(error),
                )
            )
        except workflow.WorkflowError as error:
            self.post_message(ApplyOperationFinished(error_message=str(error)))
        except Exception:
            self.post_message(ApplyOperationFinished(error_message=workflow.MSG_APPLY_FAILED))
        else:
            self.post_message(ApplyOperationFinished())

    def on_apply_event_received(self, message: ApplyEventReceived) -> None:
        if self.session.apply_operation != "apply":
            return
        self.session.apply_events.append(message.event)
        self.session.apply_event_timestamps.append(datetime.now().astimezone().strftime("%H:%M:%S"))
        self._refresh_apply_controls()
        message.stop()

    def on_apply_operation_finished(self, message: ApplyOperationFinished) -> None:
        operation = self.session.apply_operation
        self._apply_worker = None
        self.session.apply_operation = None
        self.session.apply_result = message.result
        if message.cancelled:
            self.session.apply_status = (
                workflow.MSG_APPLY_CANCELLED
                if operation == "apply"
                else workflow.MSG_DRY_RUN_CANCELLED
            )
        elif message.error_message is not None:
            self.session.apply_status = message.error_message
        elif operation == "dry-run":
            self.session.apply_status = workflow.MSG_DRY_RUN_PASSED
        else:
            self.session.apply_status = workflow.MSG_APPLY_FINISHED
        self._refresh_apply_controls()
        if operation == "apply":
            self._start_history_load()
        message.stop()

    def on_cancel_apply_requested(self, message: CancelApplyRequested) -> None:
        if self.session.apply_operation == "apply" and self._apply_worker is not None:
            self._apply_worker.cancel()
        message.stop()

    # ------------------------------------------------------------------ helpers

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        try:
            self.query_one(HeaderBar).mode = mode
            self.query_one(Statusbar).mode = mode
            self.query_one(Cmdbar).mode = mode
        except Exception:
            return

    def _set_hint(self, hint: str) -> None:
        try:
            self.query_one(Cmdbar).hint = hint
        except Exception:
            return

    def switch_view(self, view_id: str) -> None:
        """Switch the main content area + tab indicator + statusbar."""
        switcher = self.query_one("#content", ContentSwitcher)
        switcher.current = view_id
        self.query_one(ViewTabs).active = view_id
        self.query_one(Statusbar).view = view_id
        self._active_view = view_id
        if view_id == "apply":
            self._ensure_apply_bundle_loaded()
        elif view_id == "history":
            self._start_history_load()
        elif view_id == "settings":
            self._refresh_settings_view()

    def toggle_theme(self) -> None:
        current = self.theme
        next_theme = _THEMES[1] if current == _THEMES[0] else _THEMES[0]
        self.theme = next_theme
        self._refresh_settings_view()
        self._set_hint(f"theme → {next_theme}")

    # ------------------------------------------------------------------ actions (Textual Binding)

    def action_leave_mode(self) -> None:
        self._chord = None
        if self._mode != "normal":
            self._set_mode("normal")
        if isinstance(self.focused, Input):
            self.set_focus(None)
        self._set_hint("press ? for help")

    def action_open_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_enter_command(self) -> None:
        self._set_mode("command")
        self._set_hint("")

    def action_toggle_sidebar(self) -> None:
        try:
            sidebar = self.query_one("#sidebar")
        except Exception:
            return
        sidebar.toggle_class("hidden")

    # ------------------------------------------------------------------ vim chord dispatch

    def on_key(self, event: Key) -> None:
        if self._mode == "command":
            return  # Input widget owns the keystrokes
        if isinstance(self.focused, Input):
            return  # the sidebar search owns the keystrokes
        if event.key == "slash":
            self._focus_search()
            event.stop()
            return
        if self._chord == "space":
            self._chord = None
            self._resolve_space_chord(event.character or event.key)
            event.stop()
            return
        if event.key == "space" and self._chord is None:
            self._chord = "space"
            self._set_hint("␣…")
            event.stop()
            return
        if event.key == "g" and self._chord is None:
            self._chord = "g"
            self._set_hint("g…")
            event.stop()
            return
        if event.key == "Z" and self._chord is None:
            self._chord = "Z"
            self._set_hint("Z…")
            event.stop()
            return
        if self._chord == "g":
            self._handle_g_chord(event)
            return
        if self._chord == "Z":
            self._chord = None
            if (event.character or event.key) == "Z":
                self._set_hint("ZZ — bye")
                self.exit()
                event.stop()
                return
            self._set_hint("(chord cancelled)")

    def _handle_g_chord(self, event: Key) -> None:
        self._chord = None
        key = event.character or event.key
        if key in _VIEW_CHORDS:
            self.switch_view(_VIEW_CHORDS[key])
            self._set_hint(f"g{key} — {_VIEW_CHORDS[key]}")
            event.stop()
            return
        if key in {"T", "shift+t"}:
            self.toggle_theme()
            event.stop()
            return
        if key == "g":
            self._set_hint("top")
            event.stop()
            return
        self._set_hint("(chord cancelled)")

    # -------------------------------------------------------- tabs & command submission

    def on_tab_activated(self, message: TabActivated) -> None:
        self.switch_view(message.view_id)

    def on_input_submitted(self, message: Input.Submitted) -> None:
        cmd = (message.value or "").strip()
        message.input.value = ""
        self._set_mode("normal")
        if not cmd:
            return
        self._dispatch_command(cmd)

    # ------------------------------------------------------------------ command parser

    def _dispatch_command(self, cmd: str) -> None:
        command = cmd.strip().removeprefix(":").strip()
        if not command:
            return
        parts = command.split(maxsplit=1)
        verb = parts[0].lower()
        arguments = parts[1].strip() if len(parts) > 1 else ""
        self._pgsd_logger.info("tui_command", command=_LOGGED_COMMANDS.get(verb, "unknown"))

        if verb in {"q", "quit"} and not arguments:
            self.exit()
            return
        if verb in {"?", "help"} and not arguments:
            self.push_screen(HelpScreen())
            return

        if self._dispatch_theme_command(verb, arguments):
            return
        if self._dispatch_diff_command(verb, arguments):
            return
        if self._dispatch_view_command(verb, arguments):
            return
        if self._dispatch_apply_command(verb, arguments):
            return
        if self._dispatch_connection_command(verb, arguments):
            return
        if self._dispatch_rollback_command(verb, arguments):
            return

        self._set_hint("not an editor command")

    def _dispatch_theme_command(self, verb: str, arguments: str) -> bool:
        themes = {"bg=mocha": "catppuccin-mocha", "bg=latte": "catppuccin-latte"}
        theme = themes.get(arguments.lower()) if verb == "set" else None
        if theme is None:
            return False
        self.theme = theme
        self._refresh_settings_view()
        self._set_hint(f"theme → {theme}")
        return True

    def _dispatch_diff_command(self, verb: str, arguments: str) -> bool:
        if verb not in {"d", "diff"}:
            return False
        if not arguments:
            self.switch_view("diff")
            self._set_hint("Diff opened.")
            return True

        comparison = self.session.last_comparison
        matching_delta_ids = (
            [
                candidate_id
                for candidate_id, assessment in assess_deltas(comparison.deltas)
                if qualified_name(assessment.delta.target) == arguments
            ]
            if comparison is not None
            else []
        )
        if not matching_delta_ids:
            self._set_hint("not found")
            return True
        if len(matching_delta_ids) > 1:
            self._set_hint("multiple objects match; select from Overview")
            return True
        delta_id = matching_delta_ids[0]
        diff_view = self.query_one("#diff", DiffView)
        diff_view.update_from_session(self.session)
        diff_view.delta_id = delta_id
        self.switch_view("diff")
        self._set_hint("Diff selected.")
        return True

    def _dispatch_view_command(self, verb: str, arguments: str) -> bool:
        view_id = _PALETTE_VIEW_COMMANDS.get(verb)
        if view_id is None or arguments:
            return False
        self.switch_view(view_id)
        self._set_hint(f"{view_id.title()} opened.")
        return True

    def _dispatch_apply_command(self, verb: str, arguments: str) -> bool:
        if verb not in {"a", "apply"} or arguments not in {"", "--dry-run"}:
            return False
        self.switch_view("apply")
        self._set_hint("Apply opened.")
        if arguments == "--dry-run":
            self._request_palette_dry_run()
        return True

    def _dispatch_connection_command(self, verb: str, arguments: str) -> bool:
        if verb in {"c", "conn", "connection"} and not arguments:
            self.switch_view("connection")
            self._set_hint("Connection opened.")
            return True
        if verb != "conn" or not arguments.lower().startswith("switch "):
            return False

        profile_name = arguments.split(maxsplit=1)[1]
        profile_indices = [
            index
            for index, profile in enumerate(self.session.profiles)
            if profile.name == profile_name
        ]
        if not profile_indices:
            self._set_hint("profile not found")
            return True
        if len(profile_indices) > 1:
            self._set_hint("ambiguous profile name")
            return True
        self.post_message(ProfileSelected(profile_indices[0]))
        self.switch_view("connection")
        self._set_hint("Profile selected.")
        return True

    def _dispatch_rollback_command(self, verb: str, arguments: str) -> bool:
        if verb != "rollback" or not arguments or len(arguments.split()) != 1:
            return False
        self.session.selected_history_bundle_id = arguments
        self.switch_view("history")
        self._set_hint("Rollback is not available; down.sql is notes only.")
        return True

    # ------------------------------------------------------------------ space chord + search

    def _focus_search(self) -> None:
        try:
            self.query_one("#sidebar-search", Input).focus()
        except Exception:
            return

    def _resolve_space_chord(self, _key: str) -> None:
        if self._active_view != "diff":
            self._set_hint("(space leader — open Diff first)")
            return
        self._set_hint("(chord cancelled)")

    # ------------------------------------------------------------------ navigation messages

    def on_diff_requested(self, message: DiffRequested) -> None:
        self.query_one("#diff", DiffView).delta_id = message.delta_id
        self.switch_view("diff")
        self._set_hint(f"diff → {message.delta_id}")
        message.stop()

    def on_apply_requested(self, message: ApplyRequested) -> None:
        self.switch_view("apply")
        self._set_hint(":apply — opened")
        message.stop()


def run() -> None:
    """Launch the TUI (used by ``pgsd tui`` and ``pgsd``)."""
    PgsdApp().run()


if __name__ == "__main__":  # pragma: no cover
    run()
