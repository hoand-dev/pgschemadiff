"""Main composite screen: header / sidebar / tab body / statusbar / cmdbar."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.text import Text
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import ContentSwitcher, Input, Static, Tree

from domain.identity import ObjectKind
from presentation.tui.views import (
    ApplyView,
    ConnectionView,
    DiffView,
    HistoryView,
    MigrationView,
    OverviewView,
    SettingsView,
)
from presentation.tui.views._common import markup
from presentation.tui.widgets import (
    Cmdbar,
    HeaderBar,
    Statusbar,
    TabSpec,
    ViewTabs,
)
from presentation.viewdata import (
    KIND_LABELS,
    object_key,
    object_name,
    snapshot_objects,
    status_by_ref,
)

if TYPE_CHECKING:
    from textual.app import ComposeResult

    from application.diff.compare_schemas import SchemaComparisonResult
    from presentation.tui.session import TuiSession

TAB_SPECS: tuple[TabSpec, ...] = (
    TabSpec("connection", "Connection", "gc"),
    TabSpec("overview", "Overview", "go"),
    TabSpec("diff", "Diff", "gd"),
    TabSpec("migration", "Migration", "gm"),
    TabSpec("apply", "Apply", "ga"),
    TabSpec("history", "History", "gh"),
    TabSpec("settings", "Settings", "gs"),
)

_GLYPHS = {"add": "+", "mod": "~", "del": "-"}
_KIND_ICONS = {
    ObjectKind.SCHEMA: "◈",
    ObjectKind.TABLE: "▦",
    ObjectKind.VIEW: "◫",
    ObjectKind.MATERIALIZED_VIEW: "◫",
    ObjectKind.INDEX: "⌘",
    ObjectKind.SEQUENCE: "↕",
    ObjectKind.FUNCTION: "ƒ",
    ObjectKind.PROCEDURE: "ƒ",
    ObjectKind.ENUM: "τ",
    ObjectKind.COMPOSITE_TYPE: "τ",
    ObjectKind.DOMAIN_TYPE: "τ",
    ObjectKind.COLUMN: "·",
    ObjectKind.CONSTRAINT: "⌑",
    ObjectKind.TRIGGER: "↯",
    ObjectKind.POLICY: "♧",
    ObjectKind.EXTENSION: "⬡",
}


def _tree_label(kind: ObjectKind, name: str, status: str | None = None) -> Text:
    icon = _KIND_ICONS.get(kind, "·")
    glyph = f"  {_GLYPHS[status]}" if status is not None else ""
    content = markup("$icon $name$glyph", icon=icon, name=name, glyph=glyph)
    return Text(content.plain)


class MainScreen(Screen[None]):
    """Top-level screen — composes the entire pgsd chrome."""

    DEFAULT_CSS = """
    MainScreen { layout: vertical; }
    MainScreen > #body {
        height: 1fr;
        layout: horizontal;
    }
    MainScreen #sidebar {
        width: 36;
        background: $surface;
        border-right: solid $surface-lighten-1;
    }
    MainScreen #sidebar.hidden { display: none; }
    MainScreen #sidebar .sb-head {
        background: $surface;
        color: $text-muted;
        padding: 0 1;
        text-style: bold;
        border-bottom: solid $surface-lighten-1;
    }
    MainScreen #sidebar #sidebar-search {
        border: none;
        height: 1;
        background: $panel;
        margin: 0 1;
    }
    MainScreen #tree-empty { padding: 1; color: $text-muted; }
    MainScreen #tree-empty.hidden, MainScreen #schema-tree.hidden { display: none; }
    MainScreen #sidebar .sb-legend {
        dock: bottom;
        background: $surface;
        color: $text-muted;
        padding: 0 1;
        border-top: solid $surface-lighten-1;
    }
    MainScreen #sidebar Tree { background: $surface; height: 1fr; }
    MainScreen #main { width: 1fr; }
    MainScreen ContentSwitcher { height: 1fr; background: $background; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._selection_labels: dict[str, str] = {}

    def compose(self) -> ComposeResult:
        yield HeaderBar(id="hdr")
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield Static("  SCHEMA EXPLORER", classes="sb-head")
                yield Input(placeholder="/ filter…", id="sidebar-search")
                yield Static("Test connections to load objects", id="tree-empty")
                yield Tree("schemas", id="schema-tree", classes="hidden")
                yield Static(
                    "legend: [$success]+[/] add  [$warning]~[/] modify  [$error]-[/] drop",
                    classes="sb-legend",
                )
            with Vertical(id="main"):
                yield ViewTabs(TAB_SPECS, initial="overview")
                with ContentSwitcher(initial="overview", id="content"):
                    yield ConnectionView(id="connection")
                    yield OverviewView(id="overview")
                    yield DiffView(id="diff")
                    yield MigrationView(id="migration")
                    yield ApplyView(id="apply")
                    yield HistoryView(id="history")
                    yield SettingsView(id="settings")
        yield Statusbar(id="status")
        yield Cmdbar(id="cmd")

    def update_from_session(self, session: TuiSession) -> None:
        """Refresh chrome from the current profile and comparison snapshots."""
        self.query_one(HeaderBar).update_profile(session.selected_profile)
        self.query_one(Statusbar).update_comparison(session.last_comparison)
        self.query_one("#overview", OverviewView).update_comparison(session.last_comparison)
        self.query_one("#diff", DiffView).update_from_session(session)
        self.update_tree(session.last_comparison)

    def update_tree(self, comparison: SchemaComparisonResult | None) -> None:
        """Rebuild the schema/object tree from the retained comparison."""
        tree = self.query_one("#schema-tree", Tree)
        tree.clear()
        tree.show_root = False
        tree.guide_depth = 2
        self._selection_labels.clear()
        empty_state = self.query_one("#tree-empty", Static)
        tree.set_class(comparison is None, "hidden")
        empty_state.set_class(comparison is not None, "hidden")
        self.query_one(Statusbar).update_selected(None)
        if comparison is None:
            return

        schema_refs, schema_objects, unscoped_extensions = snapshot_objects(comparison)
        ref_status = status_by_ref(comparison.deltas)

        for schema_name in sorted(schema_objects):
            schema_key = f"schema:{schema_name}"
            schema_ref = schema_refs[schema_name]
            schema_node = tree.root.add(
                _tree_label(ObjectKind.SCHEMA, schema_name, ref_status.get(schema_ref)),
                expand=True,
                data=schema_key,
            )
            self._selection_labels[schema_key] = schema_name
            for kind, group_name in KIND_LABELS.items():
                refs = sorted(
                    schema_objects[schema_name].get(kind, set()),
                    key=object_key,
                )
                if not refs:
                    continue
                group_key = f"group:{schema_name}:{kind.value}"
                group_node = schema_node.add(
                    f"▾ {group_name}",
                    expand=True,
                    data=group_key,
                )
                self._selection_labels[group_key] = group_name
                for ref in refs:
                    key = object_key(ref)
                    selection_key = f"object:{key}"
                    group_node.add_leaf(
                        _tree_label(kind, object_name(ref), ref_status.get(ref)),
                        data=selection_key,
                    )
                    self._selection_labels[selection_key] = object_name(ref)

        if unscoped_extensions:
            extension_group = tree.root.add(
                "▾ extensions",
                expand=True,
                data="group:extensions",
            )
            self._selection_labels["group:extensions"] = "extensions"
            for ref in sorted(unscoped_extensions, key=object_key):
                key = object_key(ref)
                selection_key = f"object:{key}"
                extension_group.add_leaf(
                    _tree_label(
                        ObjectKind.EXTENSION,
                        object_name(ref),
                        ref_status.get(ref),
                    ),
                    data=selection_key,
                )
                self._selection_labels[selection_key] = object_name(ref)

    def on_tree_node_selected(self, event: Tree.NodeSelected[str]) -> None:
        selection_key = event.node.data
        self.query_one(Statusbar).update_selected(self._selection_labels.get(selection_key or ""))
