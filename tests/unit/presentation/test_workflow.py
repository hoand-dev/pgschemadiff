"""Tests for Textual-free presentation orchestration."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import Mock

import psycopg_pool
import pytest
from psycopg import OperationalError

from application.diff.compare_schemas import SchemaComparisonResult
from application.migration.apply import ApplyResult
from application.migration.guard import GuardResult, SourceStateMismatchError
from application.migration.history import MigrationHistoryUnavailableError
from application.sql_emit.risk import RiskLevel
from domain.database import Database
from domain.delta import DeltaSet
from domain.models import ConnectionInfo, Profile
from presentation import workflow
from presentation.composition import TuiDependencies
from shared.errors import (
    ApplyMigrationError,
    DiffError,
    InspectionError,
    ProfileLoadError,
    RiskGateError,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable
    from pathlib import Path

    from application.diff.ignore import IgnoreRules
    from application.migration.apply import ApplyEvent
    from application.migration.bundle import ValidatedBundle
    from application.migration.model import MigrationPlan
    from application.migration.ports import (
        BundleReader,
        MigrationExecutor,
        MigrationHistoryReader,
        MigrationWriter,
    )
    from infrastructure.config.yaml_loader import ProfileLoader
    from presentation.composition import (
        CompareCallable,
        ExecutorFactory,
        InspectorScope,
    )


def _profile(**changes: object) -> Profile:
    profile = Profile(
        name="local",
        source=ConnectionInfo(
            host="source.invalid", database="source", user="reader", password="secret"
        ),
        target=ConnectionInfo(
            host="target.invalid", database="target", user="writer", password="secret"
        ),
        schemas=["app"],
    )
    return profile.model_copy(update=changes)


def _dependencies(
    *,
    profile_loader: object | None = None,
    compare: object | None = None,
    migration_writer: object | None = None,
    bundle_reader: object | None = None,
    executor_factory: object | None = None,
    history_reader_factory: object | None = None,
) -> TuiDependencies:
    return TuiDependencies(
        profile_loader=cast("ProfileLoader", profile_loader or Mock()),
        inspector_scope=cast("InspectorScope", Mock()),
        migration_writer=cast("MigrationWriter", migration_writer or Mock()),
        bundle_reader=cast("BundleReader", bundle_reader or Mock()),
        executor_factory=cast("ExecutorFactory", executor_factory or Mock()),
        compare=cast("CompareCallable", compare) if compare is not None else _no_compare,
        history_reader_factory=(
            cast("Callable[[str], MigrationHistoryReader]", history_reader_factory)
            if history_reader_factory is not None
            else Mock()
        ),
    )


async def _no_compare(
    _source: str,
    _target: str,
    _schemas: list[str] | None,
    *,
    ignore: IgnoreRules | None = None,
) -> SchemaComparisonResult:
    del ignore
    return SchemaComparisonResult(
        source=Database(name="source"),
        target=Database(name="target"),
        deltas=DeltaSet(),
    )


@pytest.mark.unit
async def test_load_profiles_returns_loader_result_and_maps_errors() -> None:
    profiles = [_profile()]
    loader = Mock()
    loader.load.return_value = profiles
    assert await workflow.load_profiles(_dependencies(profile_loader=loader)) == profiles

    loader.load.side_effect = OSError("secret path")
    with pytest.raises(workflow.WorkflowError, match=workflow.MSG_PROFILES_FAILED):
        await workflow.load_profiles(_dependencies(profile_loader=loader))


@pytest.mark.unit
async def test_compare_profile_uses_target_as_current_side_and_relabels_snapshots() -> None:
    source = Database(name="source")
    target = Database(name="target")
    calls: list[tuple[str, str, list[str] | None]] = []

    async def compare(
        source_dsn: str, target_dsn: str, schemas: list[str] | None
    ) -> SchemaComparisonResult:
        calls.append((source_dsn, target_dsn, schemas))
        return SchemaComparisonResult(source=target, target=source, deltas=DeltaSet())

    profile = _profile()
    result = await workflow.compare_profile(_dependencies(compare=compare), profile)

    assert calls == [(profile.target.dsn(), profile.source.dsn(), ["app"])]
    assert result.source is source
    assert result.target is target


@pytest.mark.unit
async def test_compare_profile_passes_ignore_patterns_and_retains_profile_direction() -> None:
    source = Database(name="source")
    target = Database(name="target")
    received: list[IgnoreRules | None] = []

    async def compare(
        _source: str,
        _target: str,
        _schemas: list[str] | None,
        *,
        ignore: IgnoreRules | None = None,
    ) -> SchemaComparisonResult:
        received.append(ignore)
        return SchemaComparisonResult(source=target, target=source, deltas=DeltaSet())

    result = await workflow.compare_profile(
        _dependencies(compare=compare), _profile(ignore_patterns=["temp_*"])
    )

    assert received[0] is not None
    assert received[0].name_patterns == ("temp_*",)
    assert result.source is source
    assert result.target is target


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "message"),
    [
        (OperationalError("secret"), workflow.MSG_CONNECT_FAILED),
        (InspectionError("secret"), workflow.MSG_INSPECT_FAILED),
        (DiffError("secret"), workflow.MSG_DIFF_FAILED),
    ],
)
async def test_compare_profile_maps_failures_without_exposing_exception_text(
    error: Exception, message: str
) -> None:
    async def compare(
        _source: str, _target: str, _schemas: list[str] | None
    ) -> SchemaComparisonResult:
        raise error

    with pytest.raises(workflow.WorkflowError) as caught:
        await workflow.compare_profile(_dependencies(compare=compare), _profile())
    assert str(caught.value) == message
    assert "secret" not in str(caught.value)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("profile", "message"),
    [
        (_profile(ignore_patterns=["secret"]), "unsupported profile filters"),
        (_profile(mode="data"), "unsupported profile mode"),
    ],
)
def test_check_profile_supported_rejects_unsupported_profiles(
    profile: Profile, message: str
) -> None:
    with pytest.raises(workflow.WorkflowError, match=message):
        workflow.check_profile_supported(profile)


@pytest.mark.unit
async def test_generate_maps_risk_gate_error_verbatim(monkeypatch: pytest.MonkeyPatch) -> None:
    comparison = SchemaComparisonResult(
        source=Database(name="source"),
        target=Database(name="target"),
        deltas=DeltaSet(),
    )

    def reject(*_args: object, **_kwargs: object) -> MigrationPlan:
        raise RiskGateError("risk details")

    monkeypatch.setattr(workflow, "generate_migration", reject)
    with pytest.raises(workflow.WorkflowError, match="risk details"):
        await workflow.generate(comparison, _profile(), RiskLevel.DANGEROUS)


@pytest.mark.unit
async def test_write_bundle_uses_dependency_writer_and_maps_errors(tmp_path: Path) -> None:
    plan = cast("MigrationPlan", object())
    writer = Mock()
    writer.write.return_value = tmp_path / "bundle"
    deps = _dependencies(migration_writer=writer)

    assert await workflow.write_bundle(deps, plan, tmp_path) == tmp_path / "bundle"
    writer.write.assert_called_once_with(plan, tmp_path)

    writer.write.side_effect = OSError("secret path")
    with pytest.raises(workflow.WorkflowError) as caught:
        await workflow.write_bundle(deps, plan, tmp_path)
    assert str(caught.value) == workflow.MSG_SAVE_FAILED


@pytest.mark.unit
async def test_load_bundle_from_reads_and_validates_in_worker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bundle = cast("ValidatedBundle", object())
    reader = Mock()
    reader.read.return_value = (b"manifest", b"sql")
    calls: list[tuple[bytes, bytes]] = []

    def load_bundle(manifest: bytes, up_sql: bytes) -> ValidatedBundle:
        calls.append((manifest, up_sql))
        return bundle

    monkeypatch.setattr(workflow, "load_bundle", load_bundle)
    assert await workflow.load_bundle_from(_dependencies(bundle_reader=reader), tmp_path) is bundle
    reader.read.assert_called_once_with(tmp_path)
    assert calls == [(b"manifest", b"sql")]


@pytest.mark.unit
def test_bundle_risk_helpers_report_blocked_and_destructive_units() -> None:
    blocked = cast(
        "ValidatedBundle",
        SimpleNamespace(units=(SimpleNamespace(max_risk=RiskLevel.BLOCKED),)),
    )
    destructive = cast(
        "ValidatedBundle",
        SimpleNamespace(units=(SimpleNamespace(max_risk=RiskLevel.DESTRUCTIVE),)),
    )
    safe = cast("ValidatedBundle", SimpleNamespace(units=()))

    assert workflow.has_blocked_unit(blocked)
    assert not workflow.has_destructive_unit(blocked)
    assert workflow.has_destructive_unit(destructive)
    assert not workflow.has_blocked_unit(safe)


@pytest.mark.unit
async def test_verify_target_state_skips_legacy_bundle_without_inspection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = cast("ValidatedBundle", SimpleNamespace(format_version=1))
    monkeypatch.setattr(
        workflow,
        "open_inspector",
        lambda *_args, **_kwargs: pytest.fail("legacy bundle must not open inspector"),
    )

    result = await workflow.verify_target_state(_dependencies(), _profile(), bundle, dry_run=False)

    assert result is GuardResult.SKIPPED_LEGACY


@pytest.mark.unit
@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("result", list(GuardResult))
def test_source_check_status_preserves_every_guard_message(
    result: GuardResult, dry_run: bool
) -> None:
    messages = {
        GuardResult.MATCH: "Source state check: match.",
        GuardResult.SKIPPED_LEGACY: (
            "Bundle has no source fingerprint (format 1); the database state cannot be verified."
        ),
        GuardResult.SKIPPED_RESUME: "Source state check skipped (safe resume).",
        GuardResult.SKIPPED_APPLIED: "Source state check skipped (bundle already applied).",
    }
    expected = messages[result] if result is not GuardResult.MATCH else ""
    if dry_run:
        expected = f"{messages[result]} {workflow.MSG_DRY_RUN_PASSED}"

    assert workflow.source_check_status(result, dry_run=dry_run) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (OperationalError("secret"), workflow.MSG_DB_CONNECTION_FAILED),
        (psycopg_pool.PoolTimeout("secret"), workflow.MSG_DB_CONNECTION_FAILED),
        (RiskGateError("risk details"), "risk details"),
        (ApplyMigrationError("secret apply detail"), workflow.MSG_APPLY_FAILED),
        (RuntimeError("secret"), workflow.MSG_APPLY_FAILED),
    ],
)
async def test_run_apply_maps_failures_and_hides_unexpected_details(
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    message: str,
) -> None:
    @asynccontextmanager
    async def executor_scope() -> AsyncIterator[MigrationExecutor]:
        yield cast("MigrationExecutor", object())

    def executor_factory(*_args: object, **_kwargs: object) -> object:
        return executor_scope()

    async def fail_apply(
        _bundle: ValidatedBundle,
        _executor: MigrationExecutor,
        *,
        approve_destructive: bool,
        on_event: Callable[[ApplyEvent], None] | None,
    ) -> ApplyResult:
        _ = approve_destructive, on_event
        raise failure

    monkeypatch.setattr(workflow, "apply_migration", fail_apply)
    with pytest.raises(workflow.ApplyFailed) as caught:
        await workflow.run_apply(
            _dependencies(executor_factory=executor_factory),
            _profile(),
            cast("ValidatedBundle", object()),
            lock_timeout_ms=5_000,
            statement_timeout_ms=0,
            approve_destructive=False,
            on_event=lambda _event: None,
            history_lock=asyncio.Lock(),
        )

    assert str(caught.value) == message
    assert caught.value.result is None


@pytest.mark.unit
async def test_run_apply_preserves_apply_result_from_apply_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = ApplyResult(
        bundle_id="bundle",
        status="failed",
        unit_count=1,
        applied_unit_count=0,
        resumed=False,
        elapsed=0.1,
    )

    @asynccontextmanager
    async def executor_scope() -> AsyncIterator[MigrationExecutor]:
        yield cast("MigrationExecutor", object())

    async def fail_apply(*_args: object, **_kwargs: object) -> ApplyResult:
        raise ApplyMigrationError("secret", result=result)

    monkeypatch.setattr(workflow, "apply_migration", fail_apply)
    with pytest.raises(workflow.ApplyFailed) as caught:
        await workflow.run_apply(
            _dependencies(executor_factory=lambda *_args, **_kwargs: executor_scope()),
            _profile(),
            cast("ValidatedBundle", object()),
            lock_timeout_ms=0,
            statement_timeout_ms=0,
            approve_destructive=False,
            on_event=lambda _event: None,
            history_lock=asyncio.Lock(),
        )
    assert caught.value.result is result


@pytest.mark.unit
async def test_run_apply_propagates_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    @asynccontextmanager
    async def executor_scope() -> AsyncIterator[MigrationExecutor]:
        yield cast("MigrationExecutor", object())

    async def cancel_apply(*_args: object, **_kwargs: object) -> ApplyResult:
        raise asyncio.CancelledError

    monkeypatch.setattr(workflow, "apply_migration", cancel_apply)
    with pytest.raises(asyncio.CancelledError):
        await workflow.run_apply(
            _dependencies(executor_factory=lambda *_args, **_kwargs: executor_scope()),
            _profile(),
            cast("ValidatedBundle", object()),
            lock_timeout_ms=0,
            statement_timeout_ms=0,
            approve_destructive=False,
            on_event=lambda _event: None,
            history_lock=asyncio.Lock(),
        )


@pytest.mark.unit
async def test_read_history_maps_incompatible_layout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def unavailable(_reader: object) -> tuple[object, ...]:
        raise MigrationHistoryUnavailableError("secret layout")

    monkeypatch.setattr(workflow, "list_migration_history", unavailable)
    deps = _dependencies(history_reader_factory=lambda _conninfo: object())

    with pytest.raises(workflow.WorkflowError) as caught:
        await workflow.read_history(deps, _profile(), asyncio.Lock())
    assert str(caught.value) == workflow.MSG_HISTORY_INCOMPATIBLE


@pytest.mark.unit
@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (SourceStateMismatchError("sha256:expected", "sha256:found"), None),
        (OperationalError("secret"), workflow.MSG_DB_CONNECTION_FAILED),
        (RuntimeError("secret"), workflow.MSG_SOURCE_VERIFY_FAILED),
    ],
)
async def test_verify_target_state_maps_guard_failures(
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    message: str | None,
) -> None:
    @asynccontextmanager
    async def inspector_scope(
        _conninfo: str, *, schemas: list[str] | None = None
    ) -> AsyncIterator[object]:
        _ = schemas
        yield object()

    async def fail_verify(*_args: object) -> GuardResult:
        raise failure

    monkeypatch.setattr(workflow, "open_inspector", inspector_scope)
    monkeypatch.setattr(workflow, "verify_source_state", fail_verify)
    bundle = cast("ValidatedBundle", SimpleNamespace(format_version=2, inspected_schemas=None))

    with pytest.raises(workflow.WorkflowError) as caught:
        await workflow.verify_target_state(_dependencies(), _profile(), bundle, dry_run=False)
    expected = str(failure) if message is None else message
    assert str(caught.value) == expected


@pytest.mark.unit
async def test_verify_target_state_maps_dry_run_connectivity_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @asynccontextmanager
    async def inspector_scope(
        _conninfo: str, *, schemas: list[str] | None = None
    ) -> AsyncIterator[object]:
        _ = schemas
        yield object()

    async def match(*_args: object) -> GuardResult:
        return GuardResult.MATCH

    async def fail_connectivity(_conninfo: str) -> None:
        raise RuntimeError("secret")

    monkeypatch.setattr(workflow, "open_inspector", inspector_scope)
    monkeypatch.setattr(workflow, "verify_source_state", match)
    monkeypatch.setattr(workflow, "check_connectivity", fail_connectivity)
    bundle = cast("ValidatedBundle", SimpleNamespace(format_version=2, inspected_schemas=None))

    with pytest.raises(workflow.WorkflowError) as caught:
        await workflow.verify_target_state(_dependencies(), _profile(), bundle, dry_run=True)
    assert str(caught.value) == workflow.MSG_APPLY_FAILED


@pytest.mark.unit
async def test_load_profiles_reports_which_profile_entry_is_invalid() -> None:
    loader = Mock()
    loader.load.side_effect = ProfileLoadError("Profile 2 ('broken') has an invalid field: x.")
    with pytest.raises(workflow.WorkflowError) as caught:
        await workflow.load_profiles(_dependencies(profile_loader=loader))
    assert str(caught.value) == (
        f"{workflow.MSG_PROFILES_FAILED} Profile 2 ('broken') has an invalid field: x."
    )
