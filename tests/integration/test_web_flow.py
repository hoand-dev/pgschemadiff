"""PG18-backed end-to-end web workflow."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml
from psycopg.conninfo import conninfo_to_dict
from starlette.testclient import TestClient

from presentation.composition import create_tui_dependencies
from presentation.web.api import build_app
from presentation.web.server import ServerConfig


def _seed(dsn: str, statements: tuple[str, ...]) -> None:
    with psycopg.connect(dsn) as connection:
        for statement in statements:
            connection.execute(statement)


def _events(client: TestClient, run_id: str) -> list[dict[str, object]]:
    response = client.get(f"/api/apply/{run_id}/events")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def _assert_no_sensitive_values(payload: Any, sensitive_values: tuple[str, ...]) -> None:
    serialized = json.dumps(payload)
    assert all(value not in serialized for value in sensitive_values)


@pytest.mark.integration
def test_web_compare_generate_apply_history_flow(
    pg_test_dsn: str,
    pg_test_dsn2: str,
    tmp_path: Path,
) -> None:
    """Compare, generate, validate, run, and verify an isolated database pair."""
    _seed(
        pg_test_dsn,
        (
            "CREATE TABLE public.web_flow_extra (id integer)",
            "ALTER TABLE public.web_flow_extra ADD COLUMN note text",
        ),
    )
    source_connection = conninfo_to_dict(pg_test_dsn)
    target_connection = conninfo_to_dict(pg_test_dsn2)
    passwords = tuple(
        password
        for password in (source_connection.get("password"), target_connection.get("password"))
        if isinstance(password, str) and password
    )
    session_token = "web-flow-session-token-secret"
    sensitive_values = (*passwords, pg_test_dsn, pg_test_dsn2, session_token)
    source_connection["database"] = source_connection.pop("dbname")
    target_connection["database"] = target_connection.pop("dbname")
    config_path = tmp_path / "profiles.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "profiles": [
                    {
                        "name": "integration",
                        "source": source_connection,
                        "target": target_connection,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    origin = "http://127.0.0.1:8000"
    app = build_app(
        create_tui_dependencies(config_path),
        ServerConfig(token=session_token, port=8000),
    )
    with TestClient(app, base_url=origin) as client:
        exchange = client.get(f"/?token={session_token}", follow_redirects=False)
        assert exchange.status_code == 303
        assert client.cookies.get("pgsd_session") == session_token

        selected = client.post("/api/profiles/integration/select", json={})
        assert selected.status_code == 200, selected.text
        compared = client.post("/api/compare", json={})
        assert compared.status_code == 200, compared.text
        assert compared.json()["counts"]["added"] >= 1

        generated = client.post("/api/migration", json={"max_risk": "warning"})
        assert generated.status_code == 200, generated.text
        assert generated.json()["units"]

        written = client.post(
            "/api/migration/write", json={"output_dir": str(tmp_path / "bundles")}
        )
        assert written.status_code == 200, written.text
        bundle_path = written.json()["written_path"]
        assert isinstance(bundle_path, str)
        assert Path(bundle_path).exists()

        loaded = client.post("/api/apply/bundle", json={})
        assert loaded.status_code == 200, loaded.text
        assert loaded.json()["has_blocked"] is False

        common = {
            "approve_destructive": False,
            "lock_timeout_ms": 5000,
            "statement_timeout_ms": 0,
        }
        dry_run = client.post("/api/apply", json={**common, "dry_run": True})
        assert dry_run.status_code == 200, dry_run.text
        dry_events = _events(client, dry_run.json()["run_id"])
        assert dry_events[-1]["status"] == "dry-run-passed"

        applied = client.post("/api/apply", json={**common, "dry_run": False})
        assert applied.status_code == 200, applied.text
        apply_events = _events(client, applied.json()["run_id"])
        assert apply_events[-1]["status"] == "applied"

        history = client.get("/api/history")
        assert history.status_code == 200, history.text
        assert history.json()["runs"][0]["status"] == "applied"

        empty = client.post("/api/compare", json={})
        assert empty.status_code == 200, empty.text
        assert empty.json()["changes"] == []

        _assert_no_sensitive_values(
            (
                dry_events,
                apply_events,
                *(
                    response.json()
                    for response in (
                        selected,
                        compared,
                        generated,
                        written,
                        loaded,
                        dry_run,
                        applied,
                        history,
                        empty,
                    )
                ),
            ),
            sensitive_values,
        )
