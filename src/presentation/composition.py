"""Shared composition for supported presentation entry points."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import psycopg

from application.diff.compare_schemas import (
    SchemaComparisonResult,
    compare_schemas_with_snapshots,
)
from infrastructure.config.yaml_loader import ProfileLoader
from infrastructure.fs.bundle_reader import FilesystemBundleReader
from infrastructure.fs.migration_writer import FilesystemMigrationWriter
from infrastructure.postgres.applier import open_executor
from infrastructure.postgres.history import PostgresMigrationHistoryReader
from infrastructure.postgres.inspector import PgCatalogInspector
from infrastructure.postgres.pool import Pool

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable
    from contextlib import AbstractAsyncContextManager

    from application.diff.ignore import IgnoreRules
    from application.diff.renames import RenameAnnotations
    from application.migration.ports import (
        BundleReader,
        MigrationExecutor,
        MigrationHistoryReader,
        MigrationWriter,
    )
    from domain.database import Database
    from domain.ports import SchemaInspector

EVENT_LOOP_FACTORY = asyncio.SelectorEventLoop
"""Event loop for every entry point (CLI, TUI, web).

Psycopg's async API cannot run on Windows' default ``ProactorEventLoop``; a
selector loop is already the default on Linux and macOS.
"""

_POOL_OPEN_TIMEOUT = 5.0


class CompareCallable(Protocol):
    def __call__(
        self,
        source_conninfo: str,
        target_conninfo: str,
        schemas: list[str] | None,
        /,
        *,
        ignore: IgnoreRules | None = None,
    ) -> Awaitable[SchemaComparisonResult]: ...


class InspectorScope(Protocol):
    """Factory for opening source and target catalog inspectors."""

    def __call__(
        self,
        source_conninfo: str,
        target_conninfo: str,
        *,
        schemas: list[str] | None = None,
    ) -> AbstractAsyncContextManager[tuple[PgCatalogInspector, PgCatalogInspector]]: ...


class ExecutorFactory(Protocol):
    """Factory for the configured migration executor scope."""

    def __call__(
        self,
        conninfo: str,
        *,
        lock_timeout_ms: int = 5_000,
        statement_timeout_ms: int = 0,
    ) -> AbstractAsyncContextManager[MigrationExecutor]: ...


class _PhasedInspector:
    """Report progress around a schema inspection without changing its port."""

    def __init__(
        self,
        inspector: SchemaInspector,
        phase: str,
        on_phase: Callable[[str], None],
        *,
        after_phase: str | None = None,
    ) -> None:
        self._inspector = inspector
        self._phase = phase
        self._after_phase = after_phase
        self._on_phase = on_phase

    async def inspect(self) -> Database:
        self._on_phase(self._phase)
        snapshot = await self._inspector.inspect()
        if self._after_phase is not None:
            self._on_phase(self._after_phase)
        return snapshot


@dataclass(frozen=True)
class TuiDependencies:
    """Infrastructure dependencies supplied to the Textual app."""

    profile_loader: ProfileLoader
    inspector_scope: InspectorScope
    migration_writer: MigrationWriter
    bundle_reader: BundleReader
    executor_factory: ExecutorFactory
    compare: CompareCallable = field(default_factory=lambda: compare_conninfo)
    history_reader_factory: Callable[[str], MigrationHistoryReader] = PostgresMigrationHistoryReader


def resolve_profile_path(config_path: Path | None = None) -> Path:
    """Resolve an explicit profile path or the supported default precedence."""
    if config_path is not None:
        return config_path

    configured = os.environ.get("PGSCHEMADIFF_CONFIG")
    if configured:
        return Path(configured).expanduser()

    local = Path.cwd() / "config" / "profiles.yaml"
    if local.exists():
        return local

    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config_home) if xdg_config_home else Path.home() / ".config"
    return base / "pgschemadiff" / "profiles.yaml"


def create_profile_loader(config_path: Path | None = None) -> ProfileLoader:
    """Construct the profile loader for the resolved profile path."""
    return ProfileLoader(resolve_profile_path(config_path))


@asynccontextmanager
async def open_inspectors(
    source_conninfo: str,
    target_conninfo: str,
    *,
    schemas: list[str] | None = None,
) -> AsyncIterator[tuple[PgCatalogInspector, PgCatalogInspector]]:
    """Open both catalog inspectors using the CLI's pool timeout."""
    async with Pool(source_conninfo, open_timeout=_POOL_OPEN_TIMEOUT) as source_pool:
        source_inspector = PgCatalogInspector(source_pool, schemas=schemas)
        async with Pool(target_conninfo, open_timeout=_POOL_OPEN_TIMEOUT) as target_pool:
            target_inspector = PgCatalogInspector(target_pool, schemas=schemas)
            yield source_inspector, target_inspector


@asynccontextmanager
async def open_inspector(
    conninfo: str,
    *,
    schemas: list[str] | None = None,
) -> AsyncIterator[PgCatalogInspector]:
    """Open one catalog inspector using the CLI's pool timeout."""
    async with Pool(conninfo, open_timeout=_POOL_OPEN_TIMEOUT) as pool:
        yield PgCatalogInspector(pool, schemas=schemas)


def create_history_reader(conninfo: str) -> MigrationHistoryReader:
    """Construct the migration history reader for one connection string."""
    return PostgresMigrationHistoryReader(conninfo)


async def compare_conninfo(
    source_conninfo: str,
    target_conninfo: str,
    schemas: list[str] | None = None,
    *,
    ignore: IgnoreRules | None = None,
    renames: RenameAnnotations | None = None,
    on_phase: Callable[[str], None] | None = None,
) -> SchemaComparisonResult:
    """Compare two connections and retain both inspected database snapshots."""
    async with open_inspectors(source_conninfo, target_conninfo, schemas=schemas) as (
        source_inspector,
        target_inspector,
    ):
        source: SchemaInspector = source_inspector
        target: SchemaInspector = target_inspector
        if on_phase is not None:
            source = _PhasedInspector(source_inspector, "inspect-source", on_phase)
            target = _PhasedInspector(
                target_inspector, "inspect-target", on_phase, after_phase="compare"
            )
        return await compare_schemas_with_snapshots(source, target, renames=renames, ignore=ignore)


async def check_connectivity(conninfo: str) -> None:
    """Check target connectivity without acquiring a migration lock."""
    connection = await psycopg.AsyncConnection.connect(
        conninfo, connect_timeout=int(_POOL_OPEN_TIMEOUT)
    )
    try:
        await connection.execute("SELECT 1")
    finally:
        await connection.close()


def create_migration_writer() -> FilesystemMigrationWriter:
    """Construct the atomic filesystem migration writer."""
    return FilesystemMigrationWriter()


def create_bundle_reader() -> FilesystemBundleReader:
    """Construct the filesystem bundle reader."""
    return FilesystemBundleReader()


def create_executor(
    conninfo: str,
    *,
    lock_timeout_ms: int = 5_000,
    statement_timeout_ms: int = 0,
) -> AbstractAsyncContextManager[MigrationExecutor]:
    """Wrap the existing configured executor scope for dependency injection."""
    return open_executor(
        conninfo,
        lock_timeout_ms=lock_timeout_ms,
        statement_timeout_ms=statement_timeout_ms,
    )


def create_tui_dependencies(config_path: Path | None = None) -> TuiDependencies:
    """Construct TUI dependencies without opening PostgreSQL connections."""
    return TuiDependencies(
        profile_loader=create_profile_loader(config_path),
        inspector_scope=open_inspectors,
        migration_writer=create_migration_writer(),
        bundle_reader=create_bundle_reader(),
        executor_factory=create_executor,
    )
