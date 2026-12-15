"""Textual-free orchestration shared by presentation adapters."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import psycopg_pool
from psycopg import Error as PsycopgError

from application.diff.compare_schemas import SchemaComparisonResult
from application.diff.fingerprint import schema_fingerprint
from application.diff.ignore import IgnoreRules
from application.migration.apply import ApplyResult, apply_migration
from application.migration.bundle import load_bundle
from application.migration.generate import generate_migration
from application.migration.guard import (
    GuardResult,
    SourceStateMismatchError,
    verify_source_state,
)
from application.migration.history import (
    MigrationHistoryUnavailableError,
    list_migration_history,
)
from application.migration.render import RenderedBundle, render_bundle
from application.sql_emit.risk import RiskLevel
from presentation.composition import check_connectivity, open_inspector
from shared.errors import (
    ApplyMigrationError,
    DiffError,
    InspectionError,
    ProfileLoadError,
    RiskGateError,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from application.migration.apply import ApplyEvent
    from application.migration.bundle import ValidatedBundle
    from application.migration.history import MigrationHistoryRun
    from application.migration.model import MigrationPlan
    from domain.models import Profile
    from presentation.composition import TuiDependencies


class WorkflowError(Exception):
    """User-facing failure; ``str(error)`` is the exact message to show."""


class ApplyFailed(WorkflowError):  # noqa: N818 - public name fixed by the workflow API
    def __init__(self, message: str, result: ApplyResult | None = None) -> None:
        super().__init__(message)
        self.result = result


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
MSG_APPLY_CANCELLED = (
    "Cancelled — earlier units remain applied; an in-flight non-transactional "
    "statement may be indeterminate."
)
MSG_DRY_RUN_CANCELLED = "Dry-run cancelled."
MSG_HISTORY_INCOMPATIBLE = "History unavailable (incompatible layout)."
MSG_HISTORY_FAILED = "Could not load migration history."
MSG_HISTORY_EMPTY = "No migration history found."


async def load_profiles(deps: TuiDependencies) -> list[Profile]:
    try:
        return await asyncio.to_thread(deps.profile_loader.load)
    except ProfileLoadError as error:
        raise WorkflowError(f"{MSG_PROFILES_FAILED} {error}") from error
    except Exception as error:
        raise WorkflowError(MSG_PROFILES_FAILED) from error


def check_profile_supported(profile: Profile, *, allow_ignore_patterns: bool = False) -> None:
    if profile.ignore_patterns and not allow_ignore_patterns:
        raise WorkflowError("unsupported profile filters")
    if profile.mode != "schema-only":
        raise WorkflowError("unsupported profile mode")


def comparison_error_message(error: Exception) -> str:
    if isinstance(error, (PsycopgError, ConnectionError, TimeoutError)):
        return MSG_CONNECT_FAILED
    if isinstance(error, InspectionError):
        return MSG_INSPECT_FAILED
    if isinstance(error, DiffError):
        return MSG_DIFF_FAILED
    return MSG_COMPARE_FAILED


async def compare_profile(deps: TuiDependencies, profile: Profile) -> SchemaComparisonResult:
    try:
        if profile.ignore_patterns:
            current = await deps.compare(
                profile.target.dsn(),
                profile.source.dsn(),
                profile.schemas or None,
                ignore=IgnoreRules(name_patterns=tuple(profile.ignore_patterns)),
            )
        else:
            current = await deps.compare(
                profile.target.dsn(),
                profile.source.dsn(),
                profile.schemas or None,
            )
    except Exception as error:
        raise WorkflowError(comparison_error_message(error)) from error
    return SchemaComparisonResult(
        source=current.target,
        target=current.source,
        deltas=current.deltas,
    )


async def generate(
    comparison: SchemaComparisonResult,
    profile: Profile | None,
    max_risk: RiskLevel,
) -> tuple[MigrationPlan, RenderedBundle]:
    try:
        plan = await asyncio.to_thread(
            generate_migration,
            comparison.deltas,
            max_risk=max_risk,
            source_fingerprint=schema_fingerprint(comparison.target),
            target_fingerprint=schema_fingerprint(comparison.source),
            inspected_schemas=(profile.schemas or None) if profile is not None else None,
        )
        bundle = await asyncio.to_thread(render_bundle, plan)
    except RiskGateError as error:
        raise WorkflowError(str(error)) from error
    except Exception as error:
        raise WorkflowError(MSG_GENERATE_FAILED) from error
    return plan, bundle


async def write_bundle(deps: TuiDependencies, plan: MigrationPlan, output_dir: Path) -> Path:
    try:
        return await asyncio.to_thread(deps.migration_writer.write, plan, output_dir)
    except Exception as error:
        raise WorkflowError(MSG_SAVE_FAILED) from error


def _read_and_validate_bundle(deps: TuiDependencies, path: Path) -> ValidatedBundle:
    manifest, up_sql = deps.bundle_reader.read(path)
    return load_bundle(manifest, up_sql)


async def load_bundle_from(deps: TuiDependencies, path: Path) -> ValidatedBundle:
    try:
        return await asyncio.to_thread(_read_and_validate_bundle, deps, path)
    except Exception as error:
        raise WorkflowError(MSG_BUNDLE_FAILED) from error


def has_blocked_unit(bundle: ValidatedBundle) -> bool:
    return any(unit.max_risk is RiskLevel.BLOCKED for unit in bundle.units)


def has_destructive_unit(bundle: ValidatedBundle) -> bool:
    return any(unit.max_risk is RiskLevel.DESTRUCTIVE for unit in bundle.units)


async def verify_target_state(
    deps: TuiDependencies,
    profile: Profile,
    bundle: ValidatedBundle,
    *,
    dry_run: bool,
) -> GuardResult:
    checking_connectivity = False
    try:
        if bundle.format_version == 1:
            result = GuardResult.SKIPPED_LEGACY
        else:
            schemas = None
            if bundle.inspected_schemas is not None:
                schemas = list(bundle.inspected_schemas)
            async with open_inspector(profile.target.dsn(), schemas=schemas) as inspector:
                history = deps.history_reader_factory(profile.target.dsn())
                result = await verify_source_state(bundle, inspector, history)
        if dry_run:
            checking_connectivity = True
            await check_connectivity(profile.target.dsn())
    except SourceStateMismatchError as error:
        raise WorkflowError(str(error)) from error
    except (PsycopgError, psycopg_pool.PoolTimeout) as error:
        raise WorkflowError(MSG_DB_CONNECTION_FAILED) from error
    except Exception as error:
        message = MSG_APPLY_FAILED if checking_connectivity else MSG_SOURCE_VERIFY_FAILED
        raise WorkflowError(message) from error
    return result


def source_check_status(result: GuardResult, *, dry_run: bool) -> str:
    if result is GuardResult.SKIPPED_LEGACY:
        status = (
            "Bundle has no source fingerprint (format 1); the database state cannot be verified."
        )
    elif result is GuardResult.SKIPPED_RESUME:
        status = "Source state check skipped (safe resume)."
    elif result is GuardResult.SKIPPED_APPLIED:
        status = "Source state check skipped (bundle already applied)."
    else:
        status = "Source state check: match."
    if dry_run:
        return f"{status} {MSG_DRY_RUN_PASSED}"
    return "" if result is GuardResult.MATCH else status


async def run_apply(
    deps: TuiDependencies,
    profile: Profile,
    bundle: ValidatedBundle,
    *,
    lock_timeout_ms: int,
    statement_timeout_ms: int,
    approve_destructive: bool,
    on_event: Callable[[ApplyEvent], None],
    history_lock: asyncio.Lock,
) -> ApplyResult:
    try:
        async with (
            history_lock,
            deps.executor_factory(
                profile.target.dsn(),
                lock_timeout_ms=lock_timeout_ms,
                statement_timeout_ms=statement_timeout_ms,
            ) as executor,
        ):
            return await apply_migration(
                bundle,
                executor,
                approve_destructive=approve_destructive,
                on_event=on_event,
            )
    except (PsycopgError, psycopg_pool.PoolTimeout) as error:
        raise ApplyFailed(MSG_DB_CONNECTION_FAILED) from error
    except RiskGateError as error:
        raise ApplyFailed(str(error)) from error
    except ApplyMigrationError as error:
        result = error.result if isinstance(error.result, ApplyResult) else None
        raise ApplyFailed(MSG_APPLY_FAILED, result) from error
    except Exception as error:
        raise ApplyFailed(MSG_APPLY_FAILED) from error


async def read_history(
    deps: TuiDependencies,
    profile: Profile,
    history_lock: asyncio.Lock,
) -> tuple[MigrationHistoryRun, ...]:
    try:
        async with history_lock:
            reader = deps.history_reader_factory(profile.target.dsn())
            return await list_migration_history(reader)
    except MigrationHistoryUnavailableError as error:
        raise WorkflowError(MSG_HISTORY_INCOMPATIBLE) from error
    except Exception as error:
        raise WorkflowError(MSG_HISTORY_FAILED) from error
