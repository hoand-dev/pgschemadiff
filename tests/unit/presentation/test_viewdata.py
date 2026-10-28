from __future__ import annotations

import pytest

from application.diff.compare_schemas import SchemaComparisonResult
from application.sql_emit.risk import RiskAssessment, RiskLevel
from domain.column import Column
from domain.database import Database
from domain.delta import (
    AddColumn,
    AlterColumnType,
    DeltaOp,
    DeltaSet,
    DropColumn,
    ReplaceDomainType,
)
from domain.extension import Extension
from domain.identity import ObjectKind, ObjectRef, QualifiedName
from domain.schema import Schema
from domain.table import Table
from presentation.viewdata import (
    change_counts,
    find_snapshot_object,
    inline_changes,
    model_rows,
    object_key,
    object_name,
    op_status,
    qualified_name,
    snapshot_objects,
    status_by_ref,
    tree_rows,
    value_text,
)


def _ref(
    kind: ObjectKind,
    name: str,
    *,
    parent: ObjectRef | None = None,
    arg_signature: tuple[str, ...] | None = None,
) -> ObjectRef:
    return ObjectRef(
        kind=kind,
        qname=QualifiedName(namespace="public", name=name),
        parent=parent,
        arg_signature=arg_signature,
    )


def _table(name: str = "users", columns: tuple[Column, ...] = ()) -> Table:
    return Table(ref=_ref(ObjectKind.TABLE, name), columns=columns)


def _column(name: str = "email", *, position: int = 1, data_type: str = "text") -> Column:
    return Column(name=name, position=position, data_type=data_type)


def _database(
    name: str,
    *,
    tables: tuple[Table, ...] = (),
    extensions: tuple[Extension, ...] = (),
) -> Database:
    schema = Schema(ref=_ref(ObjectKind.SCHEMA, "public"), tables=tables)
    return Database(name=name, schemas=(schema,), extensions=extensions)


def _comparison(
    source_tables: tuple[Table, ...] = (),
    target_tables: tuple[Table, ...] = (),
    source_extensions: tuple[Extension, ...] = (),
) -> SchemaComparisonResult:
    return SchemaComparisonResult(
        source=_database("source", tables=source_tables, extensions=source_extensions),
        target=_database("target", tables=target_tables),
        deltas=DeltaSet(),
    )


def _column_delta(name: str = "email") -> tuple[ObjectRef, Column, AddColumn]:
    table_ref = _ref(ObjectKind.TABLE, "users")
    column = _column(name)
    ref = _ref(ObjectKind.COLUMN, name, parent=table_ref)
    return ref, column, AddColumn(target=ref, column=column)


@pytest.mark.parametrize(
    ("op", "expected"),
    [
        (DeltaOp.CREATE, "add"),
        (DeltaOp.DROP, "del"),
        (DeltaOp.ALTER, "mod"),
        (DeltaOp.RENAME, "mod"),
        (DeltaOp.REPLACE, "mod"),
    ],
)
def test_op_status_maps_every_delta_operation(op: DeltaOp, expected: str) -> None:
    assert op_status(op) == expected


def test_object_names_and_keys_cover_tables_columns_and_overloaded_functions() -> None:
    table = _ref(ObjectKind.TABLE, "users")
    column = _ref(ObjectKind.COLUMN, "email", parent=table)
    function = _ref(ObjectKind.FUNCTION, "f", arg_signature=("int4",))

    assert object_name(table) == "users"
    assert object_name(column) == "users.email"
    assert object_name(function) == "f(int4)"
    assert qualified_name(table) == '"public"."users"'
    assert qualified_name(column) == '"public"."users".email'
    assert qualified_name(function) == '"public"."f"(int4)'
    assert object_key(table) == "public.table.users"
    assert object_key(column) == "public.column.users.email"
    assert object_key(function) == "public.function.f(int4)"


def test_snapshot_objects_groups_tables_columns_and_unscoped_extensions() -> None:
    table = _table(columns=(_column(),))
    extension = Extension(
        ref=_ref(ObjectKind.EXTENSION, "pgcrypto"), version="1.0", installed_schema=None
    )
    comparison = _comparison(
        source_tables=(table,),
        target_tables=(_table("roles"),),
        source_extensions=(extension,),
    )

    schema_refs, schema_objects, unscoped_extensions = snapshot_objects(comparison)

    assert schema_refs == {"public": _ref(ObjectKind.SCHEMA, "public")}
    assert schema_objects["public"][ObjectKind.TABLE] == {
        table.ref,
        _ref(ObjectKind.TABLE, "roles"),
    }
    assert schema_objects["public"][ObjectKind.COLUMN] == {
        _ref(ObjectKind.COLUMN, "email", parent=table.ref)
    }
    assert unscoped_extensions == {extension.ref}


def test_status_by_ref_merges_create_and_alter_but_keeps_repeated_create() -> None:
    ref, _column, create = _column_delta()
    alter = AlterColumnType(target=ref, new_data_type="varchar")

    assert status_by_ref(DeltaSet(deltas=(create, alter))) == {ref: "mod"}
    assert status_by_ref(DeltaSet(deltas=(create, create))) == {ref: "add"}


def test_change_counts_counts_operations_and_blocked_risk() -> None:
    ref, column, create = _column_delta()
    drop = DropColumn(target=ref, column=column)
    alter = AlterColumnType(target=ref, new_data_type="varchar")
    blocked = AddColumn(target=ref, column=column)
    assessed = (
        ("d0001", RiskAssessment(create, RiskLevel.SAFE, "add column")),
        ("d0002", RiskAssessment(drop, RiskLevel.DESTRUCTIVE, "drop column")),
        ("d0003", RiskAssessment(alter, RiskLevel.WARNING, "change type")),
        ("d0004", RiskAssessment(blocked, RiskLevel.BLOCKED, "unsupported")),
    )

    assert change_counts(assessed) == {"added": 2, "modified": 1, "dropped": 1, "blocked": 1}


def test_inline_changes_formats_old_new_pairs_and_drops() -> None:
    domain_ref = _ref(ObjectKind.DOMAIN_TYPE, "account_id")
    replacement = ReplaceDomainType(
        target=domain_ref,
        old_base_type="int4",
        new_base_type="int8",
    )
    column_ref, column, _create = _column_delta()

    assert inline_changes(replacement, None, None) == ("base_type: 'int4' → 'int8'",)
    assert inline_changes(DropColumn(target=column_ref, column=column), None, None)[0].startswith(
        "- column: "
    )


def test_tree_rows_and_model_rows_render_nested_models_without_textual_widgets() -> None:
    column = _column()

    rows = tuple(tree_rows("delta", column))

    assert rows[0] == (0, "delta", None)
    assert rows[1:4] == (
        (1, "name", "'email'"),
        (1, "position", "1"),
        (1, "data_type", "'text'"),
    )
    assert tuple(model_rows(column))[:2] == ((0, "name", "'email'"), (0, "position", "1"))
    assert value_text(RiskLevel.SAFE) == "safe"
    assert value_text(("email", 1)) == "['email', 1]"


def test_find_snapshot_object_finds_column_through_parent_table() -> None:
    table = _table(columns=(_column(),))
    comparison = _comparison(source_tables=(table,))
    target = _ref(ObjectKind.COLUMN, "email", parent=table.ref)

    assert find_snapshot_object(comparison.source, target) == _column()
