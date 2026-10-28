from __future__ import annotations

import builtins
import sys
from types import ModuleType
from typing import TYPE_CHECKING

from typer.testing import CliRunner

from presentation.cli.main import app

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_web_command_shows_install_hint_when_extra_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_import = builtins.__import__

    def import_without_web_dependencies(
        name: str,
        globals: dict[str, object] | None = None,
        locals: dict[str, object] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> ModuleType:
        if name == "web.launch":
            raise ModuleNotFoundError("No module named 'starlette'", name="starlette")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", import_without_web_dependencies)

    result = CliRunner().invoke(app, ["web"])

    assert result.exit_code == 2
    assert "pip install 'pgschemadiff[web]'" in result.stderr


def test_web_command_passes_options_to_launcher(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Path | None, int, bool]] = []

    def run(*, config_path: Path | None, port: int, open_browser: bool) -> None:
        calls.append((config_path, port, open_browser))

    fake_web = ModuleType("web")
    fake_web.__dict__["__path__"] = []
    fake_launch = ModuleType("web.launch")
    fake_launch.__dict__["run"] = run
    monkeypatch.setitem(sys.modules, "web", fake_web)
    monkeypatch.setitem(sys.modules, "web.launch", fake_launch)

    result = CliRunner().invoke(app, ["web", "--port", "8123", "--no-open"])

    assert result.exit_code == 0, result.output
    assert calls == [(None, 8123, False)]
