from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from application.diff.compare_schemas import SchemaComparisonResult
from application.migration.bundle import ValidatedBundle
from application.migration.generate import generate_migration
from application.migration.render import RenderedBundle
from domain.database import Database
from domain.delta import DeltaSet
from domain.models.profile import ConnectionInfo, Profile
from presentation.web.session import Busy, WebSession


def _profile(name: str) -> Profile:
    return Profile(
        name=name,
        source=ConnectionInfo(host="source", database="db", user="user"),
        target=ConnectionInfo(host="target", database="db", user="user"),
    )


def _session_with_derived_state(profile: Profile) -> WebSession:
    comparison = SchemaComparisonResult(
        source=Database(name="source"),
        target=Database(name="target"),
        deltas=DeltaSet.from_iterable(()),
    )
    plan = generate_migration(
        comparison.deltas,
        clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
        id_factory=lambda: "migration-1",
    )
    bundle = ValidatedBundle(
        format_version=1,
        tool_version="0.1.0",
        id="bundle-1",
        slug="demo",
        created_at="2026-01-01T00:00:00Z",
        source_fingerprint=None,
        target_fingerprint=None,
        delta_count=0,
        overall_max_risk=None,
        assessments=(),
        units=(),
        up_sql_sha256="0" * 64,
    )
    return WebSession(
        selected_profile=profile,
        comparison=comparison,
        migration_plan=plan,
        rendered_bundle=RenderedBundle(dir_name="demo", files=()),
        written_bundle_path=Path("out/demo"),
        validated_bundle=bundle,
        validated_bundle_path=Path("out/demo"),
    )


def test_select_profile_invalidates_comparison_and_migration_state() -> None:
    original = _profile("original")
    session = _session_with_derived_state(original)

    selected = _profile("selected")
    session.select_profile(selected)

    assert session.selected_profile == selected
    assert session.comparison is None
    assert session.migration_plan is None
    assert session.rendered_bundle is None
    assert session.written_bundle_path is None
    assert session.validated_bundle is None
    assert session.validated_bundle_path is None


def test_selecting_equal_profile_preserves_derived_state() -> None:
    profile = _profile("same")
    session = _session_with_derived_state(profile)

    session.select_profile(_profile("same"))

    assert session.comparison is not None
    assert session.migration_plan is not None
    assert session.validated_bundle is not None


def test_exclusive_rejects_duplicate_kind_and_operations_during_apply() -> None:
    session = WebSession()

    with session.exclusive("compare"):
        assert session.active == {"compare"}
        with pytest.raises(Busy), session.exclusive("compare"):
            pass

    with session.exclusive("apply"), pytest.raises(Busy), session.exclusive("compare"):
        pass

    assert session.active == set()


def test_exclusive_releases_kind_when_body_raises() -> None:
    session = WebSession()

    with pytest.raises(RuntimeError, match="failure"), session.exclusive("bundle"):
        raise RuntimeError("failure")

    assert session.active == set()
