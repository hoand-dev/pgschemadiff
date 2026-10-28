"""In-memory state and operation guards for the local web UI."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from application.diff.compare_schemas import SchemaComparisonResult
    from application.migration.bundle import ValidatedBundle
    from application.migration.model import MigrationPlan
    from application.migration.render import RenderedBundle
    from domain.models.profile import Profile


class Busy(Exception):  # noqa: N818 - name fixed by the Task 5 public interface
    """Raised when a duplicate operation or an operation during apply is requested."""


@dataclass
class WebSession:
    """Single-user state retained for the lifetime of the web server."""

    profiles: tuple[Profile, ...] = ()
    selected_profile: Profile | None = None
    comparison: SchemaComparisonResult | None = None
    migration_plan: MigrationPlan | None = None
    rendered_bundle: RenderedBundle | None = None
    written_bundle_path: Path | None = None
    validated_bundle: ValidatedBundle | None = None
    validated_bundle_path: Path | None = None
    active: set[str] = field(default_factory=set)
    history_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def select_profile(self, profile: Profile | None) -> None:
        """Select a profile and discard state derived from the previous profile."""
        if self.selected_profile == profile:
            return
        self.selected_profile = profile
        self.comparison = None
        self.clear_migration()

    def clear_migration(self) -> None:
        """Discard migration artifacts derived from the current comparison."""
        self.migration_plan = None
        self.rendered_bundle = None
        self.written_bundle_path = None
        self.clear_apply()

    def clear_apply(self) -> None:
        """Discard validation state for the current bundle."""
        self.validated_bundle = None
        self.validated_bundle_path = None

    @contextmanager
    def exclusive(self, kind: str) -> Generator[None]:
        """Guard an operation against duplicates and concurrent apply work."""
        if kind in self.active or ("apply" in self.active and kind != "apply"):
            raise Busy
        self.active.add(kind)
        try:
            yield
        finally:
            self.active.remove(kind)
