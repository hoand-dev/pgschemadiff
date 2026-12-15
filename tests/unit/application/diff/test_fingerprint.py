"""Tests for schema fingerprints."""

from __future__ import annotations

from application.diff.fingerprint import schema_fingerprint
from domain.column import Column
from domain.database import Database
from domain.identity import ObjectKind, ObjectRef, QualifiedName
from domain.schema import Schema
from domain.table import Table


def _database(name: str = "app", *, data_type: str = "integer") -> Database:
    schema_ref = ObjectRef(
        kind=ObjectKind.SCHEMA,
        qname=QualifiedName(namespace="public", name="public"),
    )
    table_ref = ObjectRef(
        kind=ObjectKind.TABLE,
        qname=QualifiedName(namespace="public", name="items"),
    )
    table = Table(
        ref=table_ref,
        columns=(Column(name="id", position=1, data_type=data_type),),
    )
    schema = Schema(ref=schema_ref, tables=(table,))
    return Database(name=name, schemas=(schema,))


def test_schema_fingerprint_is_deterministic() -> None:
    assert schema_fingerprint(_database()) == schema_fingerprint(_database())


def test_schema_fingerprint_excludes_database_name() -> None:
    assert schema_fingerprint(_database("production")) == schema_fingerprint(_database("staging"))


def test_schema_fingerprint_changes_when_column_type_changes() -> None:
    assert schema_fingerprint(_database(data_type="integer")) != schema_fingerprint(
        _database(data_type="text")
    )


def _database_with_columns(*columns: Column) -> Database:
    schema_ref = ObjectRef(
        kind=ObjectKind.SCHEMA,
        qname=QualifiedName(namespace="public", name="public"),
    )
    table_ref = ObjectRef(
        kind=ObjectKind.TABLE,
        qname=QualifiedName(namespace="public", name="customers"),
    )
    return Database(
        name="app",
        schemas=(Schema(ref=schema_ref, tables=(Table(ref=table_ref, columns=columns),)),),
    )


def test_schema_fingerprint_ignores_physical_column_order() -> None:
    # A column added mid-table in the desired schema is appended by ADD COLUMN,
    # so the migrated database holds the same columns in another order.
    desired = _database_with_columns(
        Column(name="id", position=1, data_type="bigint"),
        Column(name="full_name", position=2, data_type="text"),
        Column(name="email", position=3, data_type="text"),
    )
    migrated = _database_with_columns(
        Column(name="id", position=1, data_type="bigint"),
        Column(name="email", position=2, data_type="text"),
        Column(name="full_name", position=4, data_type="text"),
    )

    assert schema_fingerprint(desired) == schema_fingerprint(migrated)


def test_schema_fingerprint_changes_when_column_is_added() -> None:
    before = _database_with_columns(Column(name="id", position=1, data_type="bigint"))
    after = _database_with_columns(
        Column(name="id", position=1, data_type="bigint"),
        Column(name="email", position=2, data_type="text"),
    )

    assert schema_fingerprint(before) != schema_fingerprint(after)
