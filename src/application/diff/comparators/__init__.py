"""Per-object-kind comparators for the Phase 2 diff engine (ADR-0006).

Each comparator compares the source vs. target representation of one
:class:`~domain.identity.ObjectKind` and emits the concrete
delta subclasses that describe the change.  The central
:class:`~application.diff.engine.DiffEngine` dispatches paired
objects to the matching comparator.

Public surface::

    from application.diff.comparators import (
        ColumnComparator,
        TableComparator,
        IndexComparator,
        ConstraintComparator,
        SchemaComparator,
        ExtensionComparator,
    )

``TableComparator`` delegates sub-object diffing to injected collaborators
that satisfy the :class:`ColumnComparing` / :class:`ConstraintComparing`
structural protocols (so the column/constraint comparators plug in without a
hard import dependency).
"""

from __future__ import annotations

from application.diff.comparators.column import ColumnComparator
from application.diff.comparators.composite_type import CompositeTypeComparator
from application.diff.comparators.constraint import ConstraintComparator
from application.diff.comparators.domain_type import DomainTypeComparator
from application.diff.comparators.enum import EnumComparator
from application.diff.comparators.extension import ExtensionComparator
from application.diff.comparators.function import FunctionComparator
from application.diff.comparators.index import IndexComparator
from application.diff.comparators.materialized_view import MaterializedViewComparator
from application.diff.comparators.policy import PolicyComparator
from application.diff.comparators.procedure import ProcedureComparator
from application.diff.comparators.schema import SchemaComparator
from application.diff.comparators.sequence import SequenceComparator
from application.diff.comparators.table import (
    ColumnComparing,
    ConstraintComparing,
    TableComparator,
)
from application.diff.comparators.trigger import TriggerComparator
from application.diff.comparators.view import ViewComparator

__all__ = [
    "ColumnComparator",
    "ColumnComparing",
    "CompositeTypeComparator",
    "ConstraintComparator",
    "ConstraintComparing",
    "DomainTypeComparator",
    "EnumComparator",
    "ExtensionComparator",
    "FunctionComparator",
    "IndexComparator",
    "MaterializedViewComparator",
    "PolicyComparator",
    "ProcedureComparator",
    "SchemaComparator",
    "SequenceComparator",
    "TableComparator",
    "TriggerComparator",
    "ViewComparator",
]
