"""``pgsd tui`` — launch the interactive Textual TUI."""

from __future__ import annotations

import asyncio

import typer

from presentation.composition import EVENT_LOOP_FACTORY, create_tui_dependencies
from presentation.tui import PgsdApp

tui_command = typer.Typer(help="Launch the interactive TUI.")


def launch() -> None:
    """Instantiate :class:`PgsdApp` and hand control to Textual's event loop."""
    app = PgsdApp(dependencies=create_tui_dependencies())
    asyncio.run(app.run_async(), loop_factory=EVENT_LOOP_FACTORY)
