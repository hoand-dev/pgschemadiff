"""Pure display helpers shared by presentation adapters."""

from __future__ import annotations

from collections import defaultdict
from enum import Enum
from typing import TYPE_CHECKING

from pydantic import BaseModel

from application.sql_emit.risk import RiskLevel
from domain.delta.base import DeltaOp
from domain.identity import ObjectKind, ObjectRef, QualifiedName

if TYPE_CHECKING:
    from collections.abc import Iterator

    from application.diff.compare_schemas import SchemaComparisonResult
    from application.sql_emit.risk import RiskAssessment
    from domain.delta.base import DeltaBase, DeltaSet


STAT_CARD_BY_OP: dict[DeltaOp, str] = {
    DeltaOp.CREATE: "added",
    DeltaOp.ALTER: "modified",
    DeltaOp.RENAME: "modified",
    DeltaOp.REPLACE: "modified",
    DeltaOp.DROP: "dropped",
}

KIND_LABELS = {
    ObjectKind.TABLE: "tables",
    ObjectKind.VIEW: "views",
    ObjectKind.MATERIALIZED_VIEW: "materialized views",
    ObjectKind.INDEX: "indexes",
    ObjectKind.SEQUENCE: "sequences",
    ObjectKind.FUNCTION: "functions",
    ObjectKind.PROCEDURE: "procedures",
    ObjectKind.ENUM: "enums",
    ObjectKind.COMPOSITE_TYPE: "composite types",
    ObjectKind.DOMAIN_TYPE: "domain types",
    ObjectKind.COLUMN: "columns",
    ObjectKind.CONSTRAINT: "constraints",
    ObjectKind.TRIGGER: "triggers",
    ObjectKind.POLICY: "policies",
    ObjectKind.EXTENSION: "extensions",
}

_SCHEMA_COLLECTIONS = (
    (ObjectKind.TABLE, "tables"),
    (ObjectKind.INDEX, "indexes"),
    (ObjectKind.ENUM, "enums"),
    (ObjectKind.COMPOSITE_TYPE, "composite_types"),
    (ObjectKind.DOMAIN_TYPE, "domain_types"),
    (ObjectKind.SEQUENCE, "sequences"),
    (ObjectKind.FUNCTION, "functions"),
    (ObjectKind.PROCEDURE, "procedures"),
    (ObjectKind.VIEW, "views"),
    (ObjectKind.MATERIALIZED_VIEW, "materialized_views"),
)
_CHILD_OBJECT_FIELDS = {
    ObjectKind.COLUMN: "columns",
    ObjectKind.CONSTRAINT: "constraints",
    ObjectKind.TRIGGER: "triggers",
    ObjectKind.POLICY: "policies",
}
_DELTA_METADATA = frozenset({"op", "kind", "target"})


def op_status(op: DeltaOp) -> str:
    if op is DeltaOp.CREATE:
        return "add"
    if op is DeltaOp.DROP:
        return "del"
    return "mod"


def object_name(ref: ObjectRef) -> str:
    if ref.parent is not None:
        return f"{ref.parent.qname.name}.{ref.qname.name}"
    signature = f"({', '.join(ref.arg_signature)})" if ref.arg_signature else ""
    return f"{ref.qname.name}{signature}"


def qualified_name(ref: ObjectRef) -> str:
    if ref.parent is not None:
        return f"{ref.parent.qname.fqn}.{ref.qname.name}"
    signature = f"({', '.join(ref.arg_signature)})" if ref.arg_signature else ""
    return f"{ref.qname.fqn}{signature}"


def object_key(ref: ObjectRef) -> str:
    parent = f".{ref.parent.qname.name}" if ref.parent is not None else ""
    signature = f"({', '.join(ref.arg_signature)})" if ref.arg_signature else ""
    return f"{ref.qname.namespace}.{ref.kind.value}{parent}.{ref.qname.name}{signature}"


def snapshot_objects(
    comparison: SchemaComparisonResult,
) -> tuple[
    dict[str, ObjectRef],
    dict[str, dict[ObjectKind, set[ObjectRef]]],
    set[ObjectRef],
]:
    schema_refs: dict[str, ObjectRef] = {}
    schema_objects: dict[str, dict[ObjectKind, set[ObjectRef]]] = defaultdict(
        lambda: defaultdict(set)
    )
    extensions: dict[ObjectRef, str | None] = {}

    for database in (comparison.source, comparison.target):
        for schema in database.schemas:
            schema_refs[schema.name] = schema.ref
            objects = schema_objects[schema.name]
            for kind, attribute in _SCHEMA_COLLECTIONS:
                objects[kind].update(item.ref for item in getattr(schema, attribute))
            for table in schema.tables:
                for column in table.columns:
                    objects[ObjectKind.COLUMN].add(
                        ObjectRef(
                            kind=ObjectKind.COLUMN,
                            qname=QualifiedName(
                                namespace=table.ref.qname.namespace,
                                name=column.name,
                            ),
                            parent=table.ref,
                        )
                    )
                for constraint in table.constraints:
                    objects[ObjectKind.CONSTRAINT].add(
                        ObjectRef(
                            kind=ObjectKind.CONSTRAINT,
                            qname=QualifiedName(
                                namespace=table.ref.qname.namespace,
                                name=constraint.name,
                            ),
                            parent=table.ref,
                        )
                    )
                objects[ObjectKind.TRIGGER].update(trigger.ref for trigger in table.triggers)
                objects[ObjectKind.POLICY].update(policy.ref for policy in table.policies)
        for extension in database.extensions:
            extensions[extension.ref] = extension.installed_schema

    unscoped_extensions: set[ObjectRef] = set()
    for ref, schema_name in extensions.items():
        if schema_name is not None and schema_name in schema_objects:
            schema_objects[schema_name][ObjectKind.EXTENSION].add(ref)
        else:
            unscoped_extensions.add(ref)

    return schema_refs, schema_objects, unscoped_extensions


def status_by_ref(deltas: DeltaSet) -> dict[ObjectRef, str]:
    statuses: dict[ObjectRef, str] = {}
    for delta in deltas:
        status = op_status(delta.op)
        existing = statuses.get(delta.target)
        statuses[delta.target] = status if existing is None or existing == status else "mod"
    return statuses


def change_counts(assessed: tuple[tuple[str, RiskAssessment], ...]) -> dict[str, int]:
    counts = dict.fromkeys(("added", "modified", "dropped"), 0)
    for _delta_id, assessment in assessed:
        counts[STAT_CARD_BY_OP[assessment.delta.op]] += 1
    counts["blocked"] = sum(a.level is RiskLevel.BLOCKED for _id, a in assessed)
    return counts


def value_text(value: object) -> str:
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, BaseModel):
        fields = ", ".join(
            f"{name}={value_text(getattr(value, name))}" for name in type(value).model_fields
        )
        return "{" + fields + "}"
    if isinstance(value, (tuple, list)):
        return "[" + ", ".join(value_text(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{key}: {value_text(item)}" for key, item in value.items()) + "}"
    if isinstance(value, str):
        return repr(value)
    return str(value)


def _nested_models(value: object) -> Iterator[BaseModel]:
    if isinstance(value, BaseModel):
        yield value
        for name in type(value).model_fields:
            yield from _nested_models(getattr(value, name))
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _nested_models(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _nested_models(item)


def find_snapshot_object(snapshot: BaseModel, target: ObjectRef) -> BaseModel | None:
    for model in _nested_models(snapshot):
        if getattr(model, "ref", None) == target:
            return model

    if target.parent is None:
        return None
    parent = find_snapshot_object(snapshot, target.parent)
    field_name = _CHILD_OBJECT_FIELDS.get(target.kind)
    if parent is None or field_name is None:
        return None
    for child in getattr(parent, field_name, ()):
        if not isinstance(child, BaseModel):
            continue
        if getattr(child, "ref", None) == target or getattr(child, "name", None) == (
            target.qname.name
        ):
            return child
    return None


def inline_changes(
    delta: DeltaBase,
    current_object: BaseModel | None,
    desired_object: BaseModel | None,
) -> tuple[str, ...]:
    fields = type(delta).model_fields
    names = [
        name for name in fields if name not in _DELTA_METADATA and name in delta.model_fields_set
    ]
    paired: set[str] = set()
    lines: list[str] = []
    for name in names:
        if name.startswith("old_"):
            suffix = name.removeprefix("old_")
            new_name = f"new_{suffix}"
            if new_name in names:
                lines.append(
                    f"{suffix}: {value_text(getattr(delta, name))} → "
                    f"{value_text(getattr(delta, new_name))}"
                )
                paired.update({name, new_name})
    for name in names:
        if name in paired:
            continue
        value = getattr(delta, name)
        if name.startswith("new_"):
            field_name = name.removeprefix("new_")
            if (
                current_object is not None
                and desired_object is not None
                and hasattr(current_object, field_name)
                and hasattr(desired_object, field_name)
                and getattr(desired_object, field_name) == value
            ):
                lines.append(
                    f"{field_name}: {value_text(getattr(current_object, field_name))} → "
                    f"{value_text(value)}"
                )
                continue
            lines.append(f"+ {field_name}: {value_text(value)}")
        elif name.startswith("old_"):
            lines.append(f"- {name.removeprefix('old_')}: {value_text(value)}")
        else:
            sign = "-" if delta.op.value == "drop" else "+"
            lines.append(f"{sign} {name}: {value_text(value)}")
    return tuple(lines)


def tree_rows(label: str, value: object, depth: int = 0) -> Iterator[tuple[int, str, str | None]]:
    if isinstance(value, BaseModel):
        yield depth, label, None
        yield from model_rows(value, depth + 1)
        return
    if isinstance(value, (tuple, list)) and any(isinstance(item, BaseModel) for item in value):
        yield depth, label, None
        for index, item in enumerate(value):
            yield from tree_rows(f"[{index}]", item, depth + 1)
        return
    yield depth, label, value_text(value)


def model_rows(model: BaseModel, depth: int = 0) -> Iterator[tuple[int, str, str | None]]:
    for name in type(model).model_fields:
        yield from tree_rows(name, getattr(model, name), depth)
