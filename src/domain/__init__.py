"""Domain layer — pure Pydantic models. No IO, no async, no third-party drivers."""

from domain.column import Column, GeneratedTiming, IdentitySpec
from domain.composite_type import CompositeAttribute, CompositeType
from domain.constraint import (
    CheckConstraint,
    Constraint,
    ConstraintDeferrability,
    ExclusionConstraint,
    ExclusionElement,
    FKAction,
    FKMatch,
    ForeignKeyConstraint,
    PrimaryKeyConstraint,
    UniqueConstraint,
)
from domain.database import Database
from domain.domain_type import DomainCheck, DomainType
from domain.enum_type import EnumType
from domain.extension import Extension
from domain.function import Function, FunctionArgument
from domain.identity import (
    SUB_OBJECT_KINDS,
    ObjectKind,
    ObjectRef,
    QualifiedName,
)
from domain.index import (
    Index,
    IndexKeyColumn,
    IndexMethod,
    NullsOrder,
    SortOrder,
)
from domain.materialized_view import MaterializedView
from domain.policy import Policy, PolicyCommand
from domain.ports import SchemaInspector
from domain.procedure import Procedure, ProcedureArgument
from domain.schema import Schema
from domain.sequence import Sequence
from domain.table import (
    PartitionInfo,
    PartitionOf,
    PartitionStrategy,
    Table,
)
from domain.trigger import Trigger
from domain.view import View

__all__ = [
    "SUB_OBJECT_KINDS",
    "CheckConstraint",
    "Column",
    "CompositeAttribute",
    "CompositeType",
    "Constraint",
    "ConstraintDeferrability",
    "Database",
    "DomainCheck",
    "DomainType",
    "EnumType",
    "ExclusionConstraint",
    "ExclusionElement",
    "Extension",
    "FKAction",
    "FKMatch",
    "ForeignKeyConstraint",
    "Function",
    "FunctionArgument",
    "GeneratedTiming",
    "IdentitySpec",
    "Index",
    "IndexKeyColumn",
    "IndexMethod",
    "MaterializedView",
    "NullsOrder",
    "ObjectKind",
    "ObjectRef",
    "PartitionInfo",
    "PartitionOf",
    "PartitionStrategy",
    "Policy",
    "PolicyCommand",
    "PrimaryKeyConstraint",
    "Procedure",
    "ProcedureArgument",
    "QualifiedName",
    "Schema",
    "SchemaInspector",
    "Sequence",
    "SortOrder",
    "Table",
    "Trigger",
    "UniqueConstraint",
    "View",
]
