"""Tests for delta ignore rules."""

from __future__ import annotations

from typing import Any, cast

import pytest

from application.diff import IgnoreRules
from domain.delta import (
    AlterColumnType,
    AlterExtension,
    AlterTableAttrs,
    DeltaSet,
    RenameColumn,
    RenameTable,
    SetColumnDefault,
    SetColumnNullability,
)
from domain.delta.base import DeltaBase, DeltaOp
from domain.identity import ObjectKind, ObjectRef, QualifiedName


def _table_ref(name: str = "users") -> ObjectRef:
    return ObjectRef(
        kind=ObjectKind.TABLE,
        qname=QualifiedName(namespace="public", name=name),
    )


def _column_ref(table: ObjectRef, name: str) -> ObjectRef:
    return ObjectRef(
        kind=ObjectKind.COLUMN,
        qname=QualifiedName(namespace=table.qname.namespace, name=name),
        parent=table,
    )


def test_object_rule_filters_exact_target_and_preserves_other_deltas() -> None:
    table = _table_ref()
    table_delta = AlterTableAttrs(target=table, new_owner="app_owner")
    first_column_delta = SetColumnDefault(
        target=_column_ref(table, "status"), new_default="'active'"
    )
    second_column_delta = SetColumnDefault(
        target=_column_ref(table, "created_at"), new_default="now()"
    )
    deltas = DeltaSet.from_iterable((table_delta, first_column_delta, second_column_delta))

    filtered = IgnoreRules(objects=frozenset({table})).apply(deltas)

    assert tuple(filtered) == (first_column_delta, second_column_delta)
    assert tuple(deltas) == (table_delta, first_column_delta, second_column_delta)


def test_attribute_rule_removes_only_named_bundled_table_attribute() -> None:
    table = _table_ref()
    delta = AlterTableAttrs(target=table, new_owner="app_owner", new_comment="users")
    deltas = DeltaSet.from_iterable((delta,))

    filtered = IgnoreRules(attributes=frozenset({(table, "owner")})).apply(deltas)

    assert len(filtered) == 1
    filtered_delta = filtered.deltas[0]
    assert isinstance(filtered_delta, AlterTableAttrs)
    assert filtered_delta.new_owner is None
    assert filtered_delta.new_comment == "users"
    assert delta.new_owner == "app_owner"


def test_ignoring_owner_keeps_persistence_change() -> None:
    table = _table_ref()
    delta = AlterTableAttrs(target=table, new_owner="app_owner", new_unlogged=True)
    deltas = DeltaSet.from_iterable((delta,))

    kept = IgnoreRules(attributes=frozenset({(table, "owner")})).apply(deltas)
    dropped = IgnoreRules(attributes=frozenset({(table, "owner"), (table, "unlogged")})).apply(
        deltas
    )

    assert len(kept) == 1
    kept_delta = kept.deltas[0]
    assert isinstance(kept_delta, AlterTableAttrs)
    assert kept_delta.new_owner is None
    assert kept_delta.new_unlogged is True
    assert len(dropped) == 0


def test_attribute_rules_filter_row_security_flags_independently() -> None:
    table = _table_ref()
    delta = AlterTableAttrs(
        target=table,
        new_row_security=True,
        new_force_row_security=True,
    )

    kept = IgnoreRules(attributes=frozenset({(table, "row_security")})).apply(
        DeltaSet.from_iterable((delta,))
    )
    dropped = IgnoreRules(
        attributes=frozenset({(table, "row_security"), (table, "force_row_security")})
    ).apply(DeltaSet.from_iterable((delta,)))

    assert len(kept) == 1
    assert isinstance(kept.deltas[0], AlterTableAttrs)
    assert kept.deltas[0].new_row_security is None
    assert kept.deltas[0].new_force_row_security is True
    assert dropped.is_empty()


def test_attribute_rule_filters_atomic_column_delta_only() -> None:
    table = _table_ref()
    column = _column_ref(table, "status")
    default_delta = SetColumnDefault(target=column, new_default="'active'")
    nullability_delta = SetColumnNullability(target=column, nullable=False)
    deltas = DeltaSet.from_iterable((default_delta, nullability_delta))

    filtered = IgnoreRules(attributes=frozenset({(column, "default")})).apply(deltas)

    assert tuple(filtered) == (nullability_delta,)


def test_attribute_rule_filters_column_type_and_name_changes() -> None:
    table = _table_ref()
    column = _column_ref(table, "status")
    type_delta = AlterColumnType(target=column, new_data_type="text")
    rename_delta = RenameColumn(target=column, old_name="status", new_name="state")

    filtered = IgnoreRules(attributes=frozenset({(column, "type"), (column, "name")})).apply(
        DeltaSet.from_iterable((type_delta, rename_delta))
    )

    assert filtered.is_empty()


def test_attribute_rule_strips_extension_field_and_preserves_remaining_change() -> None:
    extension = ObjectRef(
        kind=ObjectKind.EXTENSION,
        qname=QualifiedName(namespace="public", name="postgis"),
    )
    delta = AlterExtension(target=extension, new_version="2.0", new_schema="extensions")

    filtered = IgnoreRules(attributes=frozenset({(extension, "version")})).apply(
        DeltaSet.from_iterable((delta,))
    )

    assert len(filtered) == 1
    filtered_delta = filtered.deltas[0]
    assert isinstance(filtered_delta, AlterExtension)
    assert filtered_delta.new_version is None
    assert filtered_delta.new_schema == "extensions"


def test_attribute_rule_removes_delta_when_all_bundled_changes_are_ignored() -> None:
    table = _table_ref()
    delta = AlterTableAttrs(target=table, new_owner="app_owner")

    filtered = IgnoreRules(attributes=frozenset({(table, "owner")})).apply(
        DeltaSet.from_iterable((delta,))
    )

    assert filtered.is_empty()


def test_unknown_attribute_rule_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported ignored attribute"):
        IgnoreRules(attributes=frozenset({(_table_ref(), "typo")}))


def test_name_pattern_matches_case_insensitive_short_name_only() -> None:
    table = _table_ref("TEMP_cache")
    table_delta = AlterTableAttrs(target=table, new_owner="app")
    column_delta = SetColumnDefault(target=_column_ref(table, "status"), new_default="'active'")

    filtered = IgnoreRules(name_patterns=("temp_*",)).apply(
        DeltaSet.from_iterable((table_delta, column_delta))
    )

    assert tuple(filtered) == (column_delta,)


@pytest.mark.parametrize("kind", tuple(ObjectKind))
def test_name_pattern_matches_short_name_for_every_object_kind(kind: ObjectKind) -> None:
    parent = _table_ref()
    sub_object_kinds = {
        ObjectKind.COLUMN,
        ObjectKind.CONSTRAINT,
        ObjectKind.TRIGGER,
        ObjectKind.POLICY,
    }
    overloaded_kinds = {ObjectKind.FUNCTION, ObjectKind.PROCEDURE}
    target = ObjectRef(
        kind=kind,
        qname=QualifiedName(namespace="public", name="TEMP_item"),
        parent=parent if kind in sub_object_kinds else None,
        arg_signature=() if kind in overloaded_kinds else None,
    )
    delta = DeltaBase(op=DeltaOp.ALTER, target=target)

    # Exercise IgnoreRules' DeltaBase contract directly across every target kind;
    # valid per-kind concrete delta payloads are unrelated to name filtering.
    deltas = DeltaSet.model_construct(deltas=cast("Any", (delta,)))

    filtered = IgnoreRules(name_patterns=("temp_*",)).apply(deltas)

    assert filtered.is_empty()


@pytest.mark.parametrize("pattern", ["public.*", "public", "users.*"])
def test_name_pattern_does_not_match_namespace_or_parent(pattern: str) -> None:
    table = _table_ref()
    table_delta = AlterTableAttrs(target=table, new_owner="app")
    column_delta = SetColumnDefault(target=_column_ref(table, "status"), new_default="'active'")
    deltas = DeltaSet.from_iterable((table_delta, column_delta))

    assert tuple(IgnoreRules(name_patterns=(pattern,)).apply(deltas)) == tuple(deltas)


@pytest.mark.parametrize("pattern", ["OLD_*", "NEW_*"])
def test_name_pattern_matches_either_column_rename_name(pattern: str) -> None:
    column = _column_ref(_table_ref(), "old_status")
    delta = RenameColumn(target=column, old_name="old_status", new_name="new_status")

    filtered = IgnoreRules(name_patterns=(pattern,)).apply(DeltaSet.from_iterable((delta,)))

    assert filtered.is_empty()


@pytest.mark.parametrize("pattern", ["OLD_*", "NEW_*"])
def test_name_pattern_matches_either_table_rename_name_without_cascade(pattern: str) -> None:
    table = _table_ref("old_users")
    rename_delta = RenameTable(
        target=table, old_name=table.qname, new_name=_table_ref("new_users").qname
    )
    column_delta = SetColumnDefault(target=_column_ref(table, "status"), new_default="'active'")

    filtered = IgnoreRules(name_patterns=(pattern,)).apply(
        DeltaSet.from_iterable((rename_delta, column_delta))
    )

    assert tuple(filtered) == (column_delta,)


def test_empty_name_patterns_preserve_same_deltas_and_order() -> None:
    table = _table_ref("TEMP_cache")
    table_delta = AlterTableAttrs(target=table, new_owner="app")
    column_delta = SetColumnDefault(target=_column_ref(table, "status"), new_default="'active'")
    deltas = DeltaSet.from_iterable((table_delta, column_delta))

    filtered = IgnoreRules(name_patterns=()).apply(deltas)

    assert tuple(filtered) == (table_delta, column_delta)
    assert all(actual is original for actual, original in zip(filtered, deltas, strict=True))


def test_unmatched_rules_leave_delta_order_unchanged() -> None:
    table = _table_ref()
    delta = AlterTableAttrs(target=table, new_comment="users")
    deltas = DeltaSet.from_iterable((delta,))

    filtered = IgnoreRules(attributes=frozenset({(_table_ref("orders"), "comment")})).apply(deltas)

    assert tuple(filtered) == (delta,)
