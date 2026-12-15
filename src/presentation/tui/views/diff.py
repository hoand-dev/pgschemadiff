"""Diff view over retained schema snapshots and typed delta models."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.containers import Horizontal, VerticalScroll
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Static

from application.migration.generate import assess_deltas
from presentation.tui.views._common import (
    Panel,
    SectionHeader,
    chip,
    markup,
    op_chip,
    risk_chip,
    sql_content,
)
from presentation.viewdata import (
    find_snapshot_object,
    inline_changes,
    model_rows,
    qualified_name,
    tree_rows,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pydantic import BaseModel
    from textual import events
    from textual.app import ComposeResult

    from application.diff.compare_schemas import SchemaComparisonResult
    from application.migration.model import MigrationPlan
    from application.sql_emit.risk import RiskAssessment
    from domain.delta.base import DeltaBase
    from presentation.tui.session import TuiSession

_MODES = ("side", "inline", "tree")


def _model_fields(model: BaseModel, depth: int = 0) -> Iterator[Static]:
    yield from _render_tree_rows(model_rows(model, depth))


def _tree_lines(label: str, value: object, depth: int) -> Iterator[Static]:
    yield from _render_tree_rows(tree_rows(label, value, depth))


def _render_tree_rows(
    rows: Iterator[tuple[int, str, str | None]],
) -> Iterator[Static]:
    for row_depth, row_label, row_value in rows:
        indent = "  " * row_depth
        if row_value is None:
            yield Static(
                markup("$indent$label:", indent=indent, label=row_label),
                classes="tree-line",
            )
        else:
            yield Static(
                markup(
                    "$indent$label: $value",
                    indent=indent,
                    label=row_label,
                    value=row_value,
                ),
                classes="tree-line",
            )


class DiffView(Widget):
    """Inspect one assessed delta against the retained source and target snapshots."""

    comparison: reactive[SchemaComparisonResult | None] = reactive(None, recompose=True)
    migration_plan: reactive[MigrationPlan | None] = reactive(None, recompose=True)
    delta_id: reactive[str] = reactive("", recompose=True)
    mode: reactive[str] = reactive("side", recompose=True)
    profile_name: reactive[str] = reactive("", recompose=True)

    DEFAULT_CSS = """
    DiffView { height: 1fr; }
    DiffView > VerticalScroll { height: 1fr; padding: 1 2; }
    DiffView .toolbar { height: 1; margin-bottom: 1; }
    DiffView .mode-pills { width: 29; }
    DiffView .pill {
        width: 9;
        content-align: center middle;
        color: $text-muted;
        background: $boost;
        margin-right: 1;
    }
    DiffView .pill.active { background: $primary; color: $background; text-style: bold; }
    DiffView .nav { padding: 0 1; margin-left: 1; background: $boost; color: $text; }
    DiffView .jumps { height: auto; margin-bottom: 1; }
    DiffView .chip { padding: 0 1; margin-right: 1; background: $boost; color: $text-muted; }
    DiffView .chip.active { background: $primary; color: $background; text-style: bold; }
    DiffView .jumps > Static { width: auto; }
    DiffView .summary { height: auto; margin-bottom: 1; }
    DiffView .reason { height: auto; margin-bottom: 1; }
    DiffView .sides { height: auto; }
    DiffView .side { width: 1fr; }
    DiffView .side.left { margin-right: 1; }
    DiffView .side-head { text-style: bold; padding: 0 1; }
    DiffView .side-head.src { color: $secondary; }
    DiffView .side-head.tgt { color: $warning; }
    DiffView .diff-line { padding: 0 1; height: auto; }
    DiffView .diff-add { color: $success; }
    DiffView .diff-del { color: $error; }
    DiffView .tree-line { height: auto; }
    """

    def update_from_session(self, session: TuiSession) -> None:
        """Refresh the view from the current session comparison and profile."""
        self.comparison = session.last_comparison
        self.migration_plan = session.migration_plan
        self.profile_name = (
            session.selected_profile.name if session.selected_profile is not None else ""
        )

    def _assessed(self) -> tuple[tuple[str, RiskAssessment], ...]:
        if self.comparison is None:
            return ()
        return assess_deltas(self.comparison.deltas)

    def _migration_statements(self) -> tuple[str, ...]:
        plan = self.migration_plan
        if plan is None:
            return ()
        record = next((item for item in plan.assessments if item.delta_id == self.delta_id), None)
        if record is None:
            return ()
        return tuple(
            statement.sql
            for unit in plan.units
            for statement in unit.transaction_unit.statements
            if statement.delta is record.assessment.delta
        )

    def _forward_sql(self) -> ComposeResult:
        with Panel("Forward SQL"):
            statements = self._migration_statements()
            if statements:
                for statement in statements:
                    for line in statement.splitlines():
                        yield Static(sql_content(line), classes="diff-line")
            else:
                yield Static("Generate a plan to preview SQL")

    def compose(self) -> ComposeResult:
        comparison = self.comparison
        if comparison is None:
            yield SectionHeader("Diff")
            yield Static("No comparison available. Compare schemas to inspect a delta.")
            return

        assessed = self._assessed()
        selected = next(
            (
                (delta_id, assessment)
                for delta_id, assessment in assessed
                if delta_id == self.delta_id
            ),
            None,
        )
        if selected is None:
            yield SectionHeader("Diff")
            if self.delta_id:
                yield Static(markup("Unknown delta ID: $delta_id", delta_id=self.delta_id))
            else:
                yield Static("Select a changed object from Overview.")
            return

        _delta_id, assessment = selected
        delta = assessment.delta
        target = delta.target
        source_object = find_snapshot_object(comparison.source, target)
        target_object = find_snapshot_object(comparison.target, target)
        target_name = qualified_name(target)
        profile = self.profile_name or "profile"
        crumb = (
            f"{profile} · {comparison.source.name} → {comparison.target.name} · {target.kind.value}"
        )

        yield SectionHeader(f"Diff: {target_name}", crumb)
        with VerticalScroll():
            summary = (
                op_chip(delta.op.name)
                .append(" ")
                .append(chip(target.kind.value))
                .append(" ")
                .append(risk_chip(assessment.level.value))
            )
            yield Static(summary, classes="summary")
            yield Static(markup("Risk reason: $reason", reason=assessment.reason), classes="reason")
            with Horizontal(classes="toolbar"), Horizontal(classes="mode-pills"):
                for mode in _MODES:
                    classes = "pill active" if mode == self.mode else "pill"
                    yield Static(mode, classes=classes, id=f"mode-{mode}")
            with Horizontal(classes="jumps"):
                yield Static("jump:")
                yield Static("← previous", classes="nav", id="nav-previous")
                yield Static("next →", classes="nav", id="nav-next")
                for index, (candidate_id, _candidate) in enumerate(assessed):
                    classes = "chip active" if candidate_id == self.delta_id else "chip"
                    yield Static(
                        markup("$delta_id", delta_id=candidate_id),
                        classes=f"{classes} jump-chip",
                        id=f"jump-{index}",
                    )
            if self.mode == "inline":
                # Profile roles: target is the current database, source the desired schema.
                yield from self._inline(delta, target_object, source_object)
            elif self.mode == "tree":
                yield from self._tree(delta, target_object, source_object)
            else:
                yield from self._side(comparison, source_object, target_object)
            yield from self._forward_sql()
            with Panel("Rollback SQL"):
                yield Static("Rollback SQL is not generated")

    def _side(
        self,
        comparison: SchemaComparisonResult,
        source_object: BaseModel | None,
        target_object: BaseModel | None,
    ) -> ComposeResult:
        with Horizontal(classes="sides"):
            with VerticalScroll(classes="side left"):
                yield Static(
                    markup("SOURCE · $database · definitions", database=comparison.source.name),
                    classes="side-head src",
                )
                yield from self._definition(source_object)
            with VerticalScroll(classes="side"):
                yield Static(
                    markup("TARGET · $database · definitions", database=comparison.target.name),
                    classes="side-head tgt",
                )
                yield from self._definition(target_object)

    @staticmethod
    def _definition(model: BaseModel | None) -> ComposeResult:
        if model is None:
            yield Static("absent", classes="diff-line")
            return
        yield Static(markup("$model:", model=type(model).__name__), classes="diff-line")
        yield from _model_fields(model, 1)

    def _inline(
        self,
        delta: DeltaBase,
        current_object: BaseModel | None,
        desired_object: BaseModel | None,
    ) -> ComposeResult:
        with Panel("Inline changes", subtitle="typed delta fields"):
            lines = inline_changes(delta, current_object, desired_object)
            if not lines:
                yield Static("No payload fields on this delta.", classes="diff-line")
            for line in lines:
                if line.startswith("+ "):
                    content = markup("[$success]$line[/]", line=line)
                    classes = "diff-line diff-add"
                elif line.startswith("- "):
                    content = markup("[$error]$line[/]", line=line)
                    classes = "diff-line diff-del"
                else:
                    content = markup("[$text]$line[/]", line=line)
                    classes = "diff-line"
                yield Static(content, classes=classes)

    def _tree(
        self,
        delta: BaseModel,
        current_object: BaseModel | None,
        desired_object: BaseModel | None,
    ) -> ComposeResult:
        with Panel("Tree", subtitle="nested model fields"):
            yield from _tree_lines("delta", delta, 0)
            if current_object is not None:
                yield from _tree_lines("before definition", current_object, 0)
            if desired_object is not None:
                yield from _tree_lines("after definition", desired_object, 0)

    @staticmethod
    def _index(assessed: tuple[tuple[str, RiskAssessment], ...], delta_id: str) -> int | None:
        return next((index for index, item in enumerate(assessed) if item[0] == delta_id), None)

    def on_click(self, event: events.Click) -> None:
        widget_id = getattr(event.widget, "id", None) or ""
        if widget_id.startswith("mode-"):
            self.mode = widget_id.removeprefix("mode-")
            return

        assessed = self._assessed()
        if widget_id.startswith("jump-"):
            try:
                index = int(widget_id.removeprefix("jump-"))
                self.delta_id = assessed[index][0]
            except (IndexError, ValueError):
                return
            return

        current_index = self._index(assessed, self.delta_id)
        if current_index is None:
            return
        if widget_id == "nav-previous" and current_index > 0:
            self.delta_id = assessed[current_index - 1][0]
        elif widget_id == "nav-next" and current_index + 1 < len(assessed):
            self.delta_id = assessed[current_index + 1][0]
