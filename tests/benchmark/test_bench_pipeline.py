from typing import Any

import pytest

from tests.benchmark.conftest import run_pipeline
from tests.benchmark.workload import BenchWorkload, build_snapshots, count_objects


@pytest.mark.benchmark
def test_in_memory_pipeline_at_ten_thousand_objects(benchmark: Any) -> None:
    workload = BenchWorkload()
    source, target = build_snapshots(workload)
    source_objects = count_objects(source) + len(source.extensions)
    assert source_objects >= 10_000

    table_objects = 1 + workload.columns_per_table + 2 + 2
    changed_objects = (
        2 * workload.added_tables * table_objects
        + workload.added_columns
        + workload.widened_columns
        + workload.changed_indexes
        + workload.changed_views
        + workload.changed_functions
    )
    assert 0.1 <= changed_objects / source_objects <= 0.2

    result = run_pipeline(source, target)
    minimum_deltas, maximum_deltas = workload.delta_window
    assert minimum_deltas <= len(result.deltas) <= maximum_deltas
    assert len(result.assessments) == len(result.deltas)
    assert len(result.plan.delta_set) == len(result.deltas)
    assert result.bundle.files
    assert {type(delta).__name__ for delta in result.deltas} >= {
        "CreateTable",
        "DropTable",
        "DropColumn",
        "AlterColumnType",
        "ReplaceIndex",
    }
    assert tuple(name for name, _seconds in result.phase_seconds) == (
        "diff",
        "order",
        "assess",
        "generate",
        "render",
        "total",
    )

    benchmark.pedantic(lambda: run_pipeline(source, target), rounds=3, iterations=1)
    assert benchmark.stats is not None
    assert benchmark.stats["max"] < 10.0
