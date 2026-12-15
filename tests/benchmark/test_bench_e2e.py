import asyncio
from time import perf_counter

import psycopg
import pytest

from domain.database import Database
from presentation.composition import EVENT_LOOP_FACTORY, open_inspectors
from tests.benchmark.conftest import PipelineRun, run_pipeline
from tests.benchmark.workload import BenchWorkload, count_objects, seed_sql


@pytest.mark.benchmark
@pytest.mark.integration
def test_postgres_pipeline_at_ten_thousand_objects(
    pg_test_dsn: str,
    pg_test_dsn2: str,
) -> None:
    workload = BenchWorkload()
    with psycopg.connect(pg_test_dsn, autocommit=True) as connection:
        connection.execute(seed_sql(workload, "source"))
    with psycopg.connect(pg_test_dsn2, autocommit=True) as connection:
        connection.execute(seed_sql(workload, "target"))

    async def measure() -> tuple[PipelineRun, Database, float, float, float]:
        started = perf_counter()
        async with open_inspectors(
            pg_test_dsn,
            pg_test_dsn2,
            schemas=[workload.schema],
        ) as (source_inspector, target_inspector):
            inspect_started = perf_counter()
            source = await source_inspector.inspect()
            inspect_source = perf_counter() - inspect_started

            inspect_started = perf_counter()
            target = await target_inspector.inspect()
            inspect_target = perf_counter() - inspect_started

            pipeline = run_pipeline(source, target)
            total_elapsed = perf_counter() - started
            return pipeline, source, inspect_source, inspect_target, total_elapsed

    pipeline, source, inspect_source, inspect_target, total = asyncio.run(
        measure(), loop_factory=EVENT_LOOP_FACTORY
    )
    phase_seconds = dict(pipeline.phase_seconds)
    objects = count_objects(source) + len(source.extensions)
    deltas = len(pipeline.deltas)
    minimum_deltas, maximum_deltas = workload.delta_window

    print(
        f"bench e2e objects={objects} deltas={deltas} "
        f"inspect_source={inspect_source:.3f}s inspect_target={inspect_target:.3f}s "
        f"diff={phase_seconds['diff']:.3f}s order={phase_seconds['order']:.3f}s "
        f"assess={phase_seconds['assess']:.3f}s generate={phase_seconds['generate']:.3f}s "
        f"render={phase_seconds['render']:.3f}s total={total:.3f}s"
    )
    assert objects >= 10_000
    assert minimum_deltas <= deltas <= maximum_deltas
    assert total < 10.0


@pytest.mark.benchmark
@pytest.mark.integration
def test_postgres_inspect_at_one_thousand_objects(pg_test_dsn: str) -> None:
    """M1 exit gate: snapshot of a 1000-object schema completes in under 2 s."""
    workload = BenchWorkload(tables=64, views=8, functions=8, sequences=8)
    with psycopg.connect(pg_test_dsn, autocommit=True) as connection:
        connection.execute(seed_sql(workload, "source"))

    async def measure() -> tuple[Database, float]:
        async with open_inspectors(pg_test_dsn, pg_test_dsn, schemas=[workload.schema]) as (
            inspector,
            _unused,
        ):
            started = perf_counter()
            database = await inspector.inspect()
            return database, perf_counter() - started

    database, elapsed = asyncio.run(measure(), loop_factory=EVENT_LOOP_FACTORY)
    objects = count_objects(database) + len(database.extensions)
    print(f"bench inspect objects={objects} inspect={elapsed:.3f}s")
    assert objects >= 1_000
    assert elapsed < 2.0
