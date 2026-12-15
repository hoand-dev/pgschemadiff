"""The 7 TUI views (tasks ``P4-TUI-02`` … ``P4-TUI-08``).

Views render session state supplied through ``presentation.workflow`` and the
``application/`` use cases — never directly from infrastructure.
"""

from presentation.tui.views.apply import ApplyView
from presentation.tui.views.connection import ConnectionView
from presentation.tui.views.diff import DiffView
from presentation.tui.views.history import HistoryView
from presentation.tui.views.migration import MigrationView
from presentation.tui.views.overview import OverviewView
from presentation.tui.views.settings import SettingsView

__all__ = [
    "ApplyView",
    "ConnectionView",
    "DiffView",
    "HistoryView",
    "MigrationView",
    "OverviewView",
    "SettingsView",
]
