from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient

from application.sql_emit.risk import RiskLevel
from domain.models.profile import ConnectionInfo, Profile
from presentation import workflow
from presentation.web import api
from presentation.web.serialize import CAPABILITIES
from presentation.web.server import ServerConfig, create_app
from presentation.web.session import WebSession

if TYPE_CHECKING:
    from starlette.applications import Starlette

    from presentation.composition import TuiDependencies

TOKEN = "api-test-token"
PORT = 8000
ORIGIN = f"http://127.0.0.1:{PORT}"
PASSWORD = "fixture-password-must-not-leak"


class FakeProfileLoader:
    def __init__(self, config_path: Path, profiles: list[Profile]) -> None:
        self.config_path = config_path
        self.profiles = profiles
        self.calls = 0
        self.error: Exception | None = None
        self.save_error: Exception | None = None
        self.save_calls = 0

    def load(self) -> list[Profile]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.profiles

    def save(self, profiles: list[Profile]) -> None:
        self.save_calls += 1
        if self.save_error is not None:
            raise self.save_error
        self.profiles = profiles


def _profile_payload(
    name: str = "new", *, source_password: str = "", target_password: str = ""
) -> dict[str, object]:
    return {
        "name": name,
        "source": {
            "host": "source.local",
            "port": 5433,
            "database": "source_db",
            "user": "reader",
            "password": source_password,
        },
        "target": {
            "host": "target.local",
            "port": 5434,
            "database": "target_db",
            "user": "writer",
            "password": target_password,
        },
        "schemas": ["public"],
        "ignore_patterns": [],
        "mode": "schema-only",
    }


@dataclass
class ApiHarness:
    client: TestClient
    session: WebSession
    profile: Profile
    loader: FakeProfileLoader
    app: Starlette


@pytest.fixture
def api_harness(tmp_path: Path) -> ApiHarness:
    profile = Profile(
        name="local",
        source=ConnectionInfo(
            host="source.local", port=5433, database="source_db", user="reader", password=PASSWORD
        ),
        target=ConnectionInfo(
            host="target.local", port=5434, database="target_db", user="writer", password=PASSWORD
        ),
    )
    loader = FakeProfileLoader(tmp_path / "profiles.yaml", [profile])
    deps = cast("TuiDependencies", SimpleNamespace(profile_loader=loader))
    session = WebSession()
    context = api.WebContext(deps=deps, session=session)
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(
        ServerConfig(token=TOKEN, port=PORT, static_dir=static_dir),
        api_routes=api.routes(context),
    )
    client = TestClient(app, base_url=ORIGIN)
    exchange = client.get("/?token=" + TOKEN, follow_redirects=False)
    assert exchange.status_code == 303
    return ApiHarness(client, session, profile, loader, app)


def _post(client: TestClient, path: str, body: object) -> Any:
    return client.post(path, json=body, headers={"origin": ORIGIN})


def _assert_error(response: Any, status_code: int, message: str | None = None) -> None:
    assert response.status_code == status_code
    body = response.json()
    assert isinstance(body.get("error"), str)
    assert "Traceback" not in response.text
    if message is not None:
        assert body["error"] == message


@pytest.mark.unit
def test_profiles_load_lazily_and_never_serialize_password(api_harness: ApiHarness) -> None:
    first = api_harness.client.get("/api/profiles")
    second = api_harness.client.get("/api/profiles")

    assert first.status_code == second.status_code == 200
    assert api_harness.loader.calls == 1
    assert first.json()["profiles"][0]["source"]["host"] == "source.local"
    assert PASSWORD not in first.text


@pytest.mark.unit
def test_profiles_returns_safe_workflow_error(api_harness: ApiHarness) -> None:
    api_harness.loader.error = OSError("private filesystem details")

    response = api_harness.client.get("/api/profiles")

    _assert_error(response, 400, "Could not load profiles.")
    assert "private filesystem details" not in response.text


@pytest.mark.unit
def test_select_profile_updates_session_and_rejects_unknown_or_apply_busy(
    api_harness: ApiHarness,
) -> None:
    api_harness.client.get("/api/profiles")
    api_harness.session.comparison = object()  # type: ignore[assignment]
    api_harness.session.migration_plan = object()  # type: ignore[assignment]

    response = _post(api_harness.client, "/api/profiles/local/select", {})

    assert response.status_code == 200
    assert response.json()["selected"] == "local"
    assert api_harness.session.selected_profile == api_harness.profile
    assert api_harness.session.comparison is None
    assert api_harness.session.migration_plan is None
    _assert_error(_post(api_harness.client, "/api/profiles/missing/select", {}), 404)
    api_harness.session.active.add("apply")
    _assert_error(_post(api_harness.client, "/api/profiles/missing/select", {}), 404)
    _assert_error(
        _post(api_harness.client, "/api/profiles/local/select", {}),
        409,
        "Another operation is running.",
    )


@pytest.mark.unit
def test_profile_routes_reject_ambiguous_names(api_harness: ApiHarness) -> None:
    api_harness.loader.profiles.append(api_harness.profile.model_copy())

    selected = _post(api_harness.client, "/api/profiles/local/select", {})
    tested = _post(api_harness.client, "/api/profiles/local/test", {})

    _assert_error(selected, 409, "Profile name is ambiguous.")
    _assert_error(tested, 409, "Profile name is ambiguous.")


@pytest.mark.unit
def test_test_profile_reports_only_per_database_status(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def check(conninfo: str) -> None:
        if conninfo == api_harness.profile.source.dsn():
            raise RuntimeError(f"private failure {PASSWORD}")

    monkeypatch.setattr(api, "check_connectivity", check)
    api_harness.client.get("/api/profiles")

    response = _post(api_harness.client, "/api/profiles/local/test", {})

    assert response.status_code == 200
    assert response.json() == {"source": "failed", "target": "ok"}
    assert PASSWORD not in response.text
    _assert_error(_post(api_harness.client, "/api/profiles/missing/test", {}), 404)


@pytest.mark.unit
def test_compare_stores_result_clears_migration_and_handles_missing_profile(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    comparison = object()

    async def compare(_deps: TuiDependencies, _profile: Profile) -> object:
        return comparison

    monkeypatch.setattr(workflow, "compare_profile", compare)
    monkeypatch.setattr(api, "comparison_json", lambda _session: {"changes": []})
    api_harness.session.select_profile(api_harness.profile)
    api_harness.session.migration_plan = object()  # type: ignore[assignment]

    response = _post(api_harness.client, "/api/compare", {})

    assert response.status_code == 200
    assert response.json() == {"changes": []}
    assert api_harness.session.comparison is comparison
    assert api_harness.session.migration_plan is None
    api_harness.session.selected_profile = None
    _assert_error(_post(api_harness.client, "/api/compare", {}), 400, "No profile selected.")


@pytest.mark.unit
def test_compare_returns_workflow_error_for_unsupported_profile(api_harness: ApiHarness) -> None:
    profile = api_harness.profile.model_copy(update={"mode": "data-only"})
    api_harness.session.select_profile(profile)

    response = _post(api_harness.client, "/api/compare", {})

    _assert_error(response, 400, "unsupported profile mode")


@pytest.mark.unit
def test_compare_accepts_profile_ignore_patterns(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = api_harness.profile.model_copy(update={"ignore_patterns": ["temp_*"]})
    api_harness.session.select_profile(profile)

    async def compare_profile(*_args: object) -> object:
        return object()

    monkeypatch.setattr(workflow, "compare_profile", compare_profile)
    monkeypatch.setattr(api, "comparison_json", lambda _session: {"changes": []})

    response = _post(api_harness.client, "/api/compare", {})

    assert response.status_code == 200


@pytest.mark.unit
def test_compare_is_busy_during_apply(api_harness: ApiHarness) -> None:
    api_harness.session.select_profile(api_harness.profile)
    api_harness.session.active.add("apply")

    response = _post(api_harness.client, "/api/compare", {})

    _assert_error(response, 409, "Another operation is running.")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_concurrent_compare_returns_conflict(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()

    async def compare(_deps: TuiDependencies, _profile: Profile) -> object:
        entered.set()
        await release.wait()
        return object()

    monkeypatch.setattr(workflow, "compare_profile", compare)
    monkeypatch.setattr(api, "comparison_json", lambda _session: {"changes": []})
    api_harness.session.select_profile(api_harness.profile)

    async with AsyncClient(transport=ASGITransport(app=api_harness.app), base_url=ORIGIN) as client:
        await client.get("/?token=" + TOKEN, follow_redirects=False)
        first = asyncio.create_task(
            client.post("/api/compare", json={}, headers={"origin": ORIGIN})
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        second = await client.post("/api/compare", json={}, headers={"origin": ORIGIN})
        _assert_error(second, 409, "Another operation is running.")
        release.set()
        assert (await first).status_code == 200


@pytest.mark.unit
@pytest.mark.asyncio
async def test_compare_does_not_restore_result_after_profile_selection(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = api_harness.profile.model_copy(update={"name": "other"})
    api_harness.loader.profiles.append(other)
    api_harness.session.select_profile(api_harness.profile)
    entered, release = asyncio.Event(), asyncio.Event()

    async def compare(_deps: TuiDependencies, _profile: Profile) -> object:
        entered.set()
        await release.wait()
        return object()

    monkeypatch.setattr(workflow, "compare_profile", compare)
    monkeypatch.setattr(api, "comparison_json", lambda _session: {"changes": []})

    async with AsyncClient(transport=ASGITransport(app=api_harness.app), base_url=ORIGIN) as client:
        await client.get("/?token=" + TOKEN, follow_redirects=False)
        comparison = asyncio.create_task(
            client.post("/api/compare", json={}, headers={"origin": ORIGIN})
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        selected = await client.post(
            "/api/profiles/other/select", json={}, headers={"origin": ORIGIN}
        )
        assert selected.status_code == 200
        release.set()
        _assert_error(
            await comparison,
            409,
            "Session changed while operation was running.",
        )

    assert api_harness.session.selected_profile is other
    assert api_harness.session.comparison is None


@pytest.mark.unit
def test_comparison_returns_null_before_compare(api_harness: ApiHarness) -> None:
    response = api_harness.client.get("/api/comparison")

    assert response.status_code == 200
    assert response.json() is None


@pytest.mark.unit
def test_diff_returns_details_or_not_found(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert api_harness.client.get("/api/diff/delta-1").status_code == 404
    api_harness.session.comparison = object()  # type: ignore[assignment]
    monkeypatch.setattr(api, "diff_json", lambda _session, delta_id: {"delta_id": delta_id})

    response = api_harness.client.get("/api/diff/delta-1")

    assert response.status_code == 200
    assert response.json() == {"delta_id": "delta-1"}
    monkeypatch.setattr(api, "diff_json", lambda _session, _delta_id: None)
    _assert_error(api_harness.client.get("/api/diff/unknown"), 404)


@pytest.mark.unit
def test_migration_validates_risk_requires_comparison_and_serializes_result(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _assert_error(
        _post(api_harness.client, "/api/migration", {"max_risk": "safe"}),
        400,
        "Compare schemas before generating a migration.",
    )
    _assert_error(
        _post(api_harness.client, "/api/migration", {"max_risk": "blocked"}),
        400,
        "Could not generate migration bundle.",
    )
    comparison, plan, rendered = object(), object(), object()
    api_harness.session.select_profile(api_harness.profile)
    api_harness.session.comparison = comparison  # type: ignore[assignment]

    async def generate(
        _comparison: object, _profile: Profile, risk: RiskLevel
    ) -> tuple[object, object]:
        assert risk is RiskLevel.SAFE
        return plan, rendered

    monkeypatch.setattr(workflow, "generate", generate)
    monkeypatch.setattr(api, "migration_json", lambda _session: {"plan_id": "plan-1"})

    response = _post(api_harness.client, "/api/migration", {"max_risk": "safe"})

    assert response.status_code == 200
    assert response.json() == {"plan_id": "plan-1"}
    assert api_harness.session.migration_plan is plan
    assert api_harness.session.rendered_bundle is rendered


@pytest.mark.unit
@pytest.mark.asyncio
async def test_migration_does_not_restore_plan_after_profile_selection(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = api_harness.profile.model_copy(update={"name": "other"})
    api_harness.loader.profiles.append(other)
    api_harness.session.select_profile(api_harness.profile)
    api_harness.session.comparison = object()  # type: ignore[assignment]
    entered, release = asyncio.Event(), asyncio.Event()
    plan, rendered = object(), object()

    async def generate(
        _comparison: object, _profile: Profile, _risk: RiskLevel
    ) -> tuple[object, object]:
        entered.set()
        await release.wait()
        return plan, rendered

    monkeypatch.setattr(workflow, "generate", generate)
    monkeypatch.setattr(api, "migration_json", lambda _session: {"plan_id": "plan-1"})

    async with AsyncClient(transport=ASGITransport(app=api_harness.app), base_url=ORIGIN) as client:
        await client.get("/?token=" + TOKEN, follow_redirects=False)
        migration = asyncio.create_task(
            client.post(
                "/api/migration",
                json={"max_risk": "safe"},
                headers={"origin": ORIGIN},
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        selected = await client.post(
            "/api/profiles/other/select", json={}, headers={"origin": ORIGIN}
        )
        assert selected.status_code == 200
        release.set()
        _assert_error(
            await migration,
            409,
            "Session changed while operation was running.",
        )

    assert api_harness.session.selected_profile is other
    assert api_harness.session.comparison is None
    assert api_harness.session.migration_plan is None
    assert api_harness.session.rendered_bundle is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_migration_write_does_not_restore_path_after_profile_selection(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = api_harness.profile.model_copy(update={"name": "other"})
    api_harness.loader.profiles.append(other)
    api_harness.session.select_profile(api_harness.profile)
    plan = object()
    api_harness.session.migration_plan = plan  # type: ignore[assignment]
    entered, release = asyncio.Event(), asyncio.Event()
    written_path = Path("/tmp/migration-bundle")

    async def write(_deps: TuiDependencies, _plan: object, _output: Path) -> Path:
        entered.set()
        await release.wait()
        return written_path

    monkeypatch.setattr(workflow, "write_bundle", write)
    monkeypatch.setattr(api, "migration_json", lambda _session: {"written_path": str(written_path)})

    async with AsyncClient(transport=ASGITransport(app=api_harness.app), base_url=ORIGIN) as client:
        await client.get("/?token=" + TOKEN, follow_redirects=False)
        writing = asyncio.create_task(
            client.post(
                "/api/migration/write",
                json={"output_dir": "~/bundles"},
                headers={"origin": ORIGIN},
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        selected = await client.post(
            "/api/profiles/other/select", json={}, headers={"origin": ORIGIN}
        )
        assert selected.status_code == 200
        release.set()
        _assert_error(
            await writing,
            409,
            "Session changed while operation was running.",
        )

    assert api_harness.session.selected_profile is other
    assert api_harness.session.migration_plan is None
    assert api_harness.session.written_bundle_path is None


@pytest.mark.unit
def test_migration_write_requires_plan_and_stores_written_path(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _assert_error(
        _post(api_harness.client, "/api/migration/write", {"output_dir": "~/bundles"}),
        400,
    )
    plan = object()
    written_path = Path("/tmp/migration-bundle")
    api_harness.session.migration_plan = plan  # type: ignore[assignment]

    async def write(_deps: TuiDependencies, actual_plan: object, output_dir: Path) -> Path:
        assert actual_plan is plan
        assert output_dir == Path.home() / "bundles"
        return written_path

    monkeypatch.setattr(workflow, "write_bundle", write)
    monkeypatch.setattr(api, "migration_json", lambda _session: {"written_path": str(written_path)})

    response = _post(api_harness.client, "/api/migration/write", {"output_dir": "~/bundles"})

    assert response.status_code == 200
    assert response.json() == {"written_path": str(written_path)}
    assert api_harness.session.written_bundle_path == written_path


@pytest.mark.unit
def test_bundle_load_uses_written_path_and_rejects_missing_path(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _assert_error(_post(api_harness.client, "/api/apply/bundle", {}), 400)
    path = Path("/tmp/migration-bundle")
    bundle = object()
    api_harness.session.written_bundle_path = path

    async def load(_deps: TuiDependencies, requested_path: Path) -> object:
        assert requested_path == path
        return bundle

    monkeypatch.setattr(workflow, "load_bundle_from", load)
    monkeypatch.setattr(api, "bundle_json", lambda _bundle, bundle_path: {"path": str(bundle_path)})

    response = _post(api_harness.client, "/api/apply/bundle", {})

    assert response.status_code == 200
    assert response.json() == {"path": str(path)}
    assert api_harness.session.validated_bundle is bundle
    assert api_harness.session.validated_bundle_path == path


@pytest.mark.unit
@pytest.mark.asyncio
async def test_bundle_load_does_not_restore_validation_after_profile_selection(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = api_harness.profile.model_copy(update={"name": "other"})
    api_harness.loader.profiles.append(other)
    api_harness.session.select_profile(api_harness.profile)
    path = Path("/tmp/migration-bundle")
    api_harness.session.written_bundle_path = path
    entered, release = asyncio.Event(), asyncio.Event()
    bundle = object()

    async def load(_deps: TuiDependencies, _path: Path) -> object:
        entered.set()
        await release.wait()
        return bundle

    monkeypatch.setattr(workflow, "load_bundle_from", load)
    monkeypatch.setattr(api, "bundle_json", lambda _bundle, bundle_path: {"path": str(bundle_path)})

    async with AsyncClient(transport=ASGITransport(app=api_harness.app), base_url=ORIGIN) as client:
        await client.get("/?token=" + TOKEN, follow_redirects=False)
        loading = asyncio.create_task(
            client.post("/api/apply/bundle", json={}, headers={"origin": ORIGIN})
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        selected = await client.post(
            "/api/profiles/other/select", json={}, headers={"origin": ORIGIN}
        )
        assert selected.status_code == 200
        release.set()
        _assert_error(
            await loading,
            409,
            "Session changed while operation was running.",
        )

    assert api_harness.session.selected_profile is other
    assert api_harness.session.validated_bundle is None
    assert api_harness.session.validated_bundle_path is None


@pytest.mark.unit
def test_history_requires_profile_and_returns_empty_status(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _assert_error(api_harness.client.get("/api/history"), 400, "No profile selected.")
    api_harness.session.select_profile(api_harness.profile)

    async def read_history(
        _deps: TuiDependencies, _profile: Profile, _lock: asyncio.Lock
    ) -> tuple[object, ...]:
        return ()

    monkeypatch.setattr(workflow, "read_history", read_history)

    response = api_harness.client.get("/api/history")

    assert response.status_code == 200
    assert response.json() == {"runs": [], "status": "No migration history found."}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_history_does_not_return_old_profile_after_selection(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = api_harness.profile.model_copy(update={"name": "other"})
    api_harness.loader.profiles.append(other)
    api_harness.session.select_profile(api_harness.profile)
    entered, release = asyncio.Event(), asyncio.Event()

    async def read_history(
        _deps: TuiDependencies, _profile: Profile, _lock: asyncio.Lock
    ) -> tuple[object, ...]:
        entered.set()
        await release.wait()
        return ()

    monkeypatch.setattr(workflow, "read_history", read_history)

    async with AsyncClient(transport=ASGITransport(app=api_harness.app), base_url=ORIGIN) as client:
        await client.get("/?token=" + TOKEN, follow_redirects=False)
        history = asyncio.create_task(client.get("/api/history"))
        await asyncio.wait_for(entered.wait(), timeout=5)
        selected = await client.post(
            "/api/profiles/other/select", json={}, headers={"origin": ORIGIN}
        )
        assert selected.status_code == 200
        release.set()
        _assert_error(
            await history,
            409,
            "Session changed while operation was running.",
        )

    assert api_harness.session.selected_profile is other


@pytest.mark.unit
def test_settings_capabilities_and_build_app_mount_api(
    api_harness: ApiHarness, tmp_path: Path
) -> None:
    settings = api_harness.client.get("/api/settings")
    capabilities = api_harness.client.get("/api/capabilities")

    assert settings.status_code == capabilities.status_code == 200
    assert settings.json() == {
        "config_path": str(api_harness.loader.config_path),
        "theme_default": "mocha",
        "lock_timeout_ms_default": 5000,
        "statement_timeout_ms_default": 0,
        "capabilities": CAPABILITIES,
    }
    assert capabilities.json() == CAPABILITIES

    static_dir = tmp_path / "build-static"
    static_dir.mkdir()
    app = api.build_app(
        cast("TuiDependencies", SimpleNamespace(profile_loader=api_harness.loader)),
        ServerConfig(token=TOKEN, port=PORT, static_dir=static_dir),
    )
    with TestClient(app, base_url=ORIGIN) as client:
        client.get("/?token=" + TOKEN, follow_redirects=False)
        assert client.get("/api/capabilities").status_code == 200


@pytest.mark.unit
def test_invalid_request_body_is_a_safe_400(api_harness: ApiHarness) -> None:
    response = _post(api_harness.client, "/api/migration/write", [])

    _assert_error(response, 400, "Invalid request.")


@pytest.mark.unit
def test_profile_create_persists_and_returns_redacted_data(api_harness: ApiHarness) -> None:
    response = _post(api_harness.client, "/api/profiles", _profile_payload())
    assert response.status_code == 200
    assert [p.name for p in api_harness.loader.profiles] == ["local", "new"]
    assert response.json()["profiles"][-1]["name"] == "new"
    assert PASSWORD not in response.text
    assert api_harness.loader.save_calls == 1


@pytest.mark.unit
def test_profile_validation_is_safe_and_duplicate_names_conflict(api_harness: ApiHarness) -> None:
    bad = _profile_payload("bad")
    cast("dict[str, Any]", bad)["source"]["port"] = 70000
    cast("dict[str, Any]", bad)["source"]["password"] = "DO_NOT_LEAK"
    response = _post(api_harness.client, "/api/profiles", bad)
    assert response.status_code == 400
    assert response.json()["field_errors"] == {
        "source.port": "Port must be an integer from 1 to 65535."
    }
    assert "DO_NOT_LEAK" not in response.text
    duplicate = _post(api_harness.client, "/api/profiles", _profile_payload("LOCAL"))
    assert duplicate.status_code == 409


@pytest.mark.unit
def test_profile_update_preserves_blank_password_and_invalidates_selected_only(
    api_harness: ApiHarness,
) -> None:
    api_harness.client.get("/api/profiles")
    api_harness.session.select_profile(api_harness.profile)
    api_harness.session.comparison = object()  # type: ignore[assignment]
    api_harness.session.migration_plan = object()  # type: ignore[assignment]
    payload = _profile_payload("renamed")
    response = api_harness.client.put(
        "/api/profiles/local", json=payload, headers={"origin": ORIGIN}
    )
    assert response.status_code == 200
    assert api_harness.session.selected_profile is api_harness.loader.profiles[0]
    assert api_harness.session.selected_profile.name == "renamed"
    assert api_harness.session.selected_profile.source.password == PASSWORD
    assert api_harness.session.comparison is None
    assert api_harness.session.migration_plan is None


@pytest.mark.unit
def test_profile_update_preserves_omitted_fields(api_harness: ApiHarness) -> None:
    current = api_harness.profile.model_copy(
        update={"schemas": ["billing"], "ignore_patterns": ["tmp_*"]}
    )
    api_harness.loader.profiles = [current]

    response = api_harness.client.put(
        "/api/profiles/local", json={"name": "renamed"}, headers={"origin": ORIGIN}
    )

    assert response.status_code == 200
    updated = api_harness.loader.profiles[0]
    assert updated.name == "renamed"
    assert updated.schemas == ["billing"]
    assert updated.ignore_patterns == ["tmp_*"]
    assert updated.source.port == 5433
    assert updated.target.port == 5434
    assert updated.source.password == PASSWORD


@pytest.mark.unit
def test_profile_update_requires_explicit_mode_for_unsupported_profile(
    api_harness: ApiHarness,
) -> None:
    current = api_harness.profile.model_copy(update={"mode": "data-only"})
    api_harness.loader.profiles = [current]

    response = api_harness.client.put(
        "/api/profiles/local", json={"name": "renamed"}, headers={"origin": ORIGIN}
    )

    assert response.status_code == 400
    assert "mode" in response.json()["field_errors"]
    assert api_harness.loader.profiles[0].mode == "data-only"

    explicit = api_harness.client.put(
        "/api/profiles/local",
        json={"name": "renamed", "mode": "schema-only"},
        headers={"origin": ORIGIN},
    )

    assert explicit.status_code == 200
    assert api_harness.loader.profiles[0].mode == "schema-only"


@pytest.mark.unit
def test_profile_delete_and_save_failure_are_atomic(api_harness: ApiHarness) -> None:
    api_harness.client.get("/api/profiles")
    api_harness.session.select_profile(api_harness.profile)
    api_harness.session.comparison = object()  # type: ignore[assignment]
    api_harness.loader.save_error = OSError("private path and password " + PASSWORD)
    failed = api_harness.client.delete("/api/profiles/local", headers={"origin": ORIGIN})
    assert failed.status_code == 500
    assert PASSWORD not in failed.text
    assert api_harness.loader.profiles == [api_harness.profile]
    assert api_harness.session.selected_profile == api_harness.profile
    assert api_harness.session.comparison is not None
    api_harness.loader.save_error = None
    deleted = api_harness.client.delete("/api/profiles/local", headers={"origin": ORIGIN})
    assert deleted.status_code == 200
    assert api_harness.session.selected_profile is None


@pytest.mark.unit
def test_profile_mutations_reject_apply_busy_and_ambiguous_names(api_harness: ApiHarness) -> None:
    api_harness.client.get("/api/profiles")
    api_harness.session.active.add("apply")
    assert _post(api_harness.client, "/api/profiles", _profile_payload()).status_code == 409
    api_harness.session.active.clear()
    api_harness.loader.profiles.append(api_harness.profile.model_copy())
    api_harness.session.profiles = tuple(api_harness.loader.profiles)
    response = api_harness.client.put(
        "/api/profiles/local", json=_profile_payload(), headers={"origin": ORIGIN}
    )
    assert response.status_code == 409


@pytest.mark.unit
def test_profile_update_clear_password_and_missing_name(api_harness: ApiHarness) -> None:
    api_harness.client.get("/api/profiles")
    payload = _profile_payload("local")
    cast("dict[str, Any]", payload)["source"]["password"] = "discard-me"
    cast("dict[str, Any]", payload)["target"]["password"] = "discard-me-too"
    cast("dict[str, Any]", payload)["source"]["clear_password"] = True
    cast("dict[str, Any]", payload)["target"]["clear_password"] = True
    response = api_harness.client.put(
        "/api/profiles/local", json=payload, headers={"origin": ORIGIN}
    )
    assert response.status_code == 200
    updated = api_harness.loader.profiles[0]
    assert updated.source.password == updated.target.password == ""
    assert "discard-me" not in response.text
    assert (
        api_harness.client.put(
            "/api/profiles/missing", json=_profile_payload(), headers={"origin": ORIGIN}
        ).status_code
        == 404
    )
    assert (
        api_harness.client.delete("/api/profiles/missing", headers={"origin": ORIGIN}).status_code
        == 404
    )


@pytest.mark.unit
def test_inactive_profile_mutations_preserve_selected_derived_state(
    api_harness: ApiHarness,
) -> None:
    other = api_harness.profile.model_copy(update={"name": "other"})
    api_harness.loader.profiles.append(other)
    api_harness.client.get("/api/profiles")
    api_harness.session.select_profile(api_harness.profile)
    comparison, migration_plan = object(), object()
    api_harness.session.comparison = comparison  # type: ignore[assignment]
    api_harness.session.migration_plan = migration_plan  # type: ignore[assignment]

    response = api_harness.client.put(
        "/api/profiles/other", json=_profile_payload("renamed"), headers={"origin": ORIGIN}
    )

    assert response.status_code == 200
    assert api_harness.session.selected_profile is api_harness.profile
    assert api_harness.session.comparison is comparison
    assert api_harness.session.migration_plan is migration_plan

    deleted = api_harness.client.delete("/api/profiles/renamed", headers={"origin": ORIGIN})

    assert deleted.status_code == 200
    assert api_harness.session.selected_profile is api_harness.profile
    assert api_harness.session.comparison is comparison
    assert api_harness.session.migration_plan is migration_plan


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "mode", "port"),
    [("  ", "schema-only", 5432), ("bad", "data-only", 5432), ("bad", "schema-only", True)],
)
def test_profile_create_rejects_invalid_name_mode_and_port(
    api_harness: ApiHarness, name: str, mode: str, port: object
) -> None:
    payload = _profile_payload(name)
    cast("dict[str, Any]", payload)["mode"] = mode
    cast("dict[str, Any]", payload)["source"]["port"] = port
    response = _post(api_harness.client, "/api/profiles", payload)
    assert response.status_code == 400
    assert response.json()["field_errors"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_profile_mutation_guard_spans_save_and_blocks_apply(
    api_harness: ApiHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, release = threading.Event(), threading.Event()
    original_save = api_harness.loader.save

    def blocked_save(profiles: list[Profile]) -> None:
        started.set()
        assert release.wait(5)
        original_save(profiles)

    monkeypatch.setattr(api_harness.loader, "save", blocked_save)
    async with AsyncClient(transport=ASGITransport(app=api_harness.app), base_url=ORIGIN) as client:
        await client.get("/?token=" + TOKEN, follow_redirects=False)
        mutation = asyncio.create_task(
            client.post("/api/profiles", json=_profile_payload(), headers={"origin": ORIGIN})
        )
        assert await asyncio.to_thread(started.wait, 5)
        assert "profile-mutation" in api_harness.session.active
        concurrent_mutation = await client.post(
            "/api/profiles", json=_profile_payload("second"), headers={"origin": ORIGIN}
        )
        assert concurrent_mutation.status_code == 409
        blocked_apply = await client.post(
            "/api/apply",
            json={
                "dry_run": True,
                "approve_destructive": False,
                "lock_timeout_ms": 0,
                "statement_timeout_ms": 0,
            },
            headers={"origin": ORIGIN},
        )
        assert blocked_apply.status_code == 409
        release.set()
        assert (await mutation).status_code == 200


@pytest.mark.unit
def test_profile_mutations_reread_file_and_keep_external_changes(api_harness: ApiHarness) -> None:
    api_harness.client.get("/api/profiles")
    api_harness.session.select_profile(api_harness.session.profiles[0])
    comparison = object()
    api_harness.session.comparison = comparison  # type: ignore[assignment]
    # Edited outside the web UI after it loaded; the real loader returns fresh objects.
    external = api_harness.profile.model_copy(update={"name": "external"})
    api_harness.loader.profiles = [api_harness.profile.model_copy(), external]

    created = _post(api_harness.client, "/api/profiles", _profile_payload("new"))
    assert created.status_code == 200
    assert [p.name for p in api_harness.loader.profiles] == ["local", "external", "new"]
    assert api_harness.session.comparison is comparison

    api_harness.loader.profiles = [p.model_copy() for p in api_harness.loader.profiles]
    updated = api_harness.client.put(
        "/api/profiles/local", json=_profile_payload("renamed"), headers={"origin": ORIGIN}
    )
    assert updated.status_code == 200
    selected = api_harness.session.selected_profile
    assert selected is not None
    assert selected.name == "renamed"
    assert api_harness.session.comparison is None

    api_harness.loader.profiles = [p.model_copy() for p in api_harness.loader.profiles]
    deleted = api_harness.client.delete("/api/profiles/renamed", headers={"origin": ORIGIN})
    assert deleted.status_code == 200
    assert api_harness.session.selected_profile is None
    assert [p.name for p in api_harness.loader.profiles] == ["external", "new"]
