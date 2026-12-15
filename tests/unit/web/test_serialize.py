from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING

from application.diff.compare_schemas import SchemaComparisonResult
from application.migration.apply import ApplyResult, UnitStarted
from application.migration.bundle import ValidatedBundle, load_bundle
from application.migration.generate import assess_deltas, generate_migration
from application.migration.history import MigrationHistoryRun, MigrationHistoryUnit
from application.migration.render import RenderedBundle, render_bundle
from application.sql_emit.risk import RiskLevel
from domain.column import Column
from domain.database import Database
from domain.delta import AlterColumnType, CreateTable, DeltaSet, DropTable
from domain.identity import ObjectKind, ObjectRef, QualifiedName
from domain.models.profile import ConnectionInfo, Profile
from domain.schema import Schema
from domain.table import Table
from presentation.web.serialize import (
    bundle_json,
    comparison_json,
    connection_json,
    diff_json,
    event_json,
    history_json,
    migration_json,
    profiles_json,
    result_json,
)
from presentation.web.session import WebSession

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from application.migration.model import MigrationPlan


FINGERPRINT = f"sha256:{'0' * 64}"
CREATED_AT = datetime(2026, 1, 2, tzinfo=UTC)


def _table(name: str, data_type: str = "integer") -> Table:
    ref = ObjectRef(
        kind=ObjectKind.TABLE,
        qname=QualifiedName(namespace="public", name=name),
    )
    return Table(
        ref=ref,
        columns=(Column(name="id", position=1, data_type=data_type, nullable=False),),
    )


def _schema(*tables: Table) -> Schema:
    ref = ObjectRef(
        kind=ObjectKind.SCHEMA,
        qname=QualifiedName(namespace="public", name="public"),
    )
    return Schema(ref=ref, tables=tables)


def _profile() -> Profile:
    return Profile(
        name="fixture",
        source=ConnectionInfo(
            host="source.example", database="app", user="reader", password="secret"
        ),
        target=ConnectionInfo(
            host="target.example", database="app", user="writer", password="secret"
        ),
        schemas=["public"],
        ignore_patterns=["scratch_*"],
        mode="schema-only",
    )


def _fixtures() -> tuple[
    Profile,
    SchemaComparisonResult,
    tuple[MigrationPlan, RenderedBundle, ValidatedBundle],
]:
    profile = _profile()
    old_users = _table("users")
    new_users = _table("users", "bigint")
    old_obsolete = _table("obsolete")
    new_audit = _table("audit_log")

    create_delta = CreateTable(target=new_audit.ref, table=new_audit)
    alter_delta = AlterColumnType(
        target=ObjectRef(
            kind=ObjectKind.COLUMN,
            qname=QualifiedName(namespace="public", name="id"),
            parent=old_users.ref,
        ),
        new_data_type="bigint",
    )
    drop_delta = DropTable(target=old_obsolete.ref, table=old_obsolete)
    # Profile roles, as compare_profile returns them: source is the desired
    # schema, target the current database the bundle changes.
    comparison = SchemaComparisonResult(
        source=Database(name="source_db", schemas=(_schema(new_users, new_audit),)),
        target=Database(name="target_db", schemas=(_schema(old_users, old_obsolete),)),
        deltas=DeltaSet.from_iterable((create_delta, alter_delta, drop_delta)),
    )

    plan = generate_migration(
        DeltaSet.from_iterable((create_delta,)),
        max_risk=RiskLevel.DANGEROUS,
        source_fingerprint=FINGERPRINT,
        target_fingerprint=FINGERPRINT,
        slug="fixture",
        clock=lambda: CREATED_AT,
        id_factory=lambda: "migration-1",
    )
    rendered = render_bundle(plan)
    bundle_files = dict(rendered.files)
    bundle = load_bundle(bundle_files["manifest.json"], bundle_files["up.sql"])
    return profile, comparison, (plan, rendered, bundle)


def test_serializers_match_snapshot_and_never_expose_password(snapshot: SnapshotAssertion) -> None:
    profile, comparison, migration_parts = _fixtures()
    plan, rendered, bundle = migration_parts
    session = WebSession(
        profiles=(profile,),
        selected_profile=profile,
        comparison=comparison,
        migration_plan=plan,
        rendered_bundle=rendered,
        written_bundle_path=Path("out/fixture"),
        validated_bundle=bundle,
        validated_bundle_path=Path("out/fixture"),
    )
    assessed = assess_deltas(comparison.deltas)
    delta_ids = [delta_id for delta_id, _assessment in assessed]
    now = CREATED_AT
    history = (
        MigrationHistoryRun(
            bundle_id="bundle-1",
            status="applied",
            started_at=now,
            finished_at=now,
            up_sql_sha256=sha256(dict(rendered.files)["up.sql"]).hexdigest(),
            units=(
                MigrationHistoryUnit(
                    index=0,
                    status="applied",
                    transactional=True,
                    started_at=now,
                    finished_at=now,
                    failed_statement_index=None,
                    error_class=None,
                    sqlstate=None,
                ),
            ),
        ),
    )
    diffs = [diff_json(session, delta_id) for delta_id in delta_ids]
    serialized = {
        "connection": connection_json(profile.source),
        "profiles": profiles_json(session, Path("profiles.yaml")),
        "comparison": comparison_json(session),
        "diffs": diffs,
        "unknown_diff": diff_json(session, "nope"),
        "migration": migration_json(session),
        "bundle": bundle_json(bundle, Path("out/fixture")),
        "event": event_json(
            UnitStarted(
                unit_index=0,
                unit_count=1,
                statement_count=1,
                delta_ids=("d0001",),
                line_range=(8, 8),
                elapsed=0.25,
            )
        ),
        "result": result_json(
            ApplyResult(
                bundle_id="bundle-1",
                status="failed",
                unit_count=1,
                applied_unit_count=0,
                resumed=False,
                elapsed=0.5,
                failed_unit_index=0,
                failed_statement_index=0,
                delta_id="d0001",
                line_range=(8, 8),
                error_class="RuntimeError",
                manual_inspection_required=True,
            )
        ),
        "history": history_json(history),
    }

    serialized_json = json.dumps(serialized, sort_keys=True)
    assert "secret" not in serialized_json
    assert profile.source.dsn() not in serialized_json
    assert serialized["unknown_diff"] is None
    assert diffs[1] is not None
    assert diffs[1]["forward_sql"] == []
    event = serialized["event"]
    assert isinstance(event, dict)
    assert event["delta_ids"] == ["d0001"]
    result = serialized["result"]
    assert isinstance(result, dict)
    assert result["line_range"] == [8, 8]
    no_plan_diff = diff_json(WebSession(comparison=comparison), delta_ids[0])
    assert no_plan_diff is not None
    assert no_plan_diff["forward_sql"] is None
    assert serialized == snapshot


def test_diff_reads_profile_target_as_current_database() -> None:
    # compare_profile stores snapshots by profile role: source is the desired
    # schema, target is the database the bundle changes.
    current_users = _table("users")
    desired_users = _table("users", "bigint")
    delta = AlterColumnType(
        target=ObjectRef(
            kind=ObjectKind.COLUMN,
            qname=QualifiedName(namespace="public", name="id"),
            parent=current_users.ref,
        ),
        new_data_type="bigint",
    )
    comparison = SchemaComparisonResult(
        source=Database(name="desired_db", schemas=(_schema(desired_users),)),
        target=Database(name="current_db", schemas=(_schema(current_users),)),
        deltas=DeltaSet.from_iterable((delta,)),
    )

    diff = diff_json(WebSession(comparison=comparison), "d0001")

    assert diff is not None
    inline, tree = diff["inline"], diff["tree"]
    assert isinstance(inline, list)
    assert isinstance(tree, list)
    assert "data_type: 'integer' → 'bigint'" in inline
    labels = [row[1] for row in tree]
    values = [row[2] for row in tree]
    before, after = labels.index("before definition"), labels.index("after definition")
    assert "'integer'" in values[before:after]
    assert "'bigint'" in values[after:]
