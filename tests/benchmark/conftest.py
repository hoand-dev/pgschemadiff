"""Benchmark fixtures and pipeline helpers.

One benchmark object is one inspector-returned catalog object, not a Database
or Schema wrapper: table, column, index, constraint, view, sequence, function,
trigger, extension, or another supported object type. Nested table entries
count individually.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from typing import TYPE_CHECKING, cast

from application.diff.comparators import (
    ColumnComparator,
    ConstraintComparator,
    FunctionComparator,
    IndexComparator,
    SchemaComparator,
    SequenceComparator,
    TableComparator,
    ViewComparator,
)
from application.diff.dependencies import order_deltas
from application.diff.engine import Comparator, DiffEngine
from application.diff.fingerprint import schema_fingerprint
from application.migration.generate import assess_deltas, generate_migration
from application.migration.render import RenderedBundle, render_bundle
from application.sql_emit.risk import RiskAssessment, RiskLevel
from tests.integration.conftest import (
    pg_admin_dsn,
    pg_test_dsn,
    pg_test_dsn2,
    postgres_container,
)

if TYPE_CHECKING:
    from application.migration.model import MigrationPlan
    from domain.database import Database
    from domain.delta import DeltaSet

__all__ = ["pg_admin_dsn", "pg_test_dsn", "pg_test_dsn2", "postgres_container"]


@dataclass(frozen=True)
class PipelineRun:
    """Results and timings for the public diff-to-bundle pipeline."""

    deltas: DeltaSet
    assessments: tuple[tuple[str, RiskAssessment], ...]
    plan: MigrationPlan
    bundle: RenderedBundle
    phase_seconds: tuple[tuple[str, float], ...]


def _diff_engine(source: Database, target: Database) -> DiffEngine:
    source_table_owners = {table.ref: table.owner for table in source.all_tables()}
    target_table_owners = {table.ref: table.owner for table in target.all_tables()}
    return DiffEngine(
        comparators=(
            SchemaComparator(),
            SequenceComparator(
                source_table_owners=source_table_owners,
                target_table_owners=target_table_owners,
            ),
            FunctionComparator(target_functions=target.all_functions()),
            ViewComparator(),
            TableComparator(
                column_comparator=ColumnComparator(),
                constraint_comparator=ConstraintComparator(),
            ),
            cast("Comparator", IndexComparator()),
        )
    )


def run_pipeline(source: Database, target: Database) -> PipelineRun:
    """Run and time diff, ordering, assessment, generation, and rendering."""
    phase_seconds: list[tuple[str, float]] = []
    pipeline_started = perf_counter()

    phase_started = perf_counter()
    deltas = _diff_engine(source, target).diff(source, target)
    phase_seconds.append(("diff", perf_counter() - phase_started))

    phase_started = perf_counter()
    ordered_deltas = order_deltas(deltas)
    phase_seconds.append(("order", perf_counter() - phase_started))

    phase_started = perf_counter()
    assessments = assess_deltas(ordered_deltas)
    phase_seconds.append(("assess", perf_counter() - phase_started))

    phase_started = perf_counter()
    plan = generate_migration(
        ordered_deltas,
        max_risk=RiskLevel.DESTRUCTIVE,
        source_fingerprint=schema_fingerprint(source),
        target_fingerprint=schema_fingerprint(target),
        clock=lambda: datetime(2026, 10, 26, tzinfo=UTC),
        id_factory=lambda: "bench-pipeline",
    )
    phase_seconds.append(("generate", perf_counter() - phase_started))

    phase_started = perf_counter()
    bundle = render_bundle(plan)
    phase_seconds.append(("render", perf_counter() - phase_started))
    phase_seconds.append(("total", perf_counter() - pipeline_started))

    return PipelineRun(
        deltas=ordered_deltas,
        assessments=assessments,
        plan=plan,
        bundle=bundle,
        phase_seconds=tuple(phase_seconds),
    )
