"""Pure JSON view models for the local web UI."""

from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
from typing import TYPE_CHECKING, cast

from application.migration.generate import assess_deltas
from presentation.viewdata import (
    KIND_LABELS,
    change_counts,
    find_snapshot_object,
    inline_changes,
    model_rows,
    object_key,
    object_name,
    qualified_name,
    snapshot_objects,
    status_by_ref,
    tree_rows,
)
from presentation.workflow import has_blocked_unit, has_destructive_unit

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

    from application.migration.apply import ApplyEvent, ApplyResult
    from application.migration.bundle import ValidatedBundle
    from application.migration.history import MigrationHistoryRun
    from application.migration.render import RenderedBundle
    from domain.database import Database
    from domain.delta import Delta
    from domain.identity import ObjectRef
    from domain.models.profile import ConnectionInfo
    from presentation.web.session import WebSession


CAPABILITIES: dict[str, bool] = {
    "ai_review": False,
    "dependency_graph": False,
    "lock_estimates": False,
    "row_counts": False,
    "preflight_probes": False,
    "delta_selection": False,
    "pause_apply": False,
    "executable_rollback": False,
    "editable_settings": False,
}


def connection_json(info: ConnectionInfo) -> dict[str, object]:
    """Return connection details without its password or full DSN."""
    return {
        "host": info.host,
        "port": info.port,
        "database": info.database,
        "user": info.user,
        "display": info.display(),
    }


def profiles_json(session: WebSession, config_path: Path) -> dict[str, object]:
    """Serialize loaded profiles and current selection without credentials."""
    return {
        "config_path": str(config_path),
        "selected": session.selected_profile.name if session.selected_profile else None,
        "profiles": [
            {
                "name": profile.name,
                "source": connection_json(profile.source),
                "target": connection_json(profile.target),
                "schemas": list(profile.schemas),
                "mode": profile.mode,
                "ignore_patterns": list(profile.ignore_patterns),
            }
            for profile in session.profiles
        ],
    }


def comparison_json(session: WebSession) -> dict[str, object] | None:
    """Serialize comparison counts, object tree, and ordered changes."""
    comparison = session.comparison
    if comparison is None:
        return None

    assessed = assess_deltas(comparison.deltas)
    delta_ids_by_ref: dict[ObjectRef, list[str]] = {}
    changes: list[dict[str, object]] = []
    for delta_id, risk in assessed:
        delta = cast("Delta", risk.delta)
        delta_ids_by_ref.setdefault(delta.target, []).append(delta_id)
        changes.append(
            {
                "delta_id": delta_id,
                "op": delta.op.value,
                "kind": delta.kind,
                "schema": delta.target.qname.namespace,
                "object": object_name(delta.target),
                "qualified_name": qualified_name(delta.target),
                "risk": risk.level.value,
                "reason": risk.reason,
            }
        )

    schema_refs, schema_objects, _unscoped_extensions = snapshot_objects(comparison)
    statuses = status_by_ref(comparison.deltas)
    tree: list[dict[str, object]] = []
    for schema_name in sorted(schema_objects):
        groups: list[dict[str, object]] = []
        for kind, label in KIND_LABELS.items():
            refs = sorted(schema_objects[schema_name].get(kind, set()), key=object_key)
            if not refs:
                continue
            groups.append(
                {
                    "kind": kind.value,
                    "label": label,
                    "objects": [
                        {
                            "name": object_name(ref),
                            "kind": ref.kind.value,
                            "status": statuses.get(ref),
                            "delta_ids": delta_ids_by_ref.get(ref, []),
                        }
                        for ref in refs
                    ],
                }
            )
        tree.append(
            {
                "name": schema_name,
                "status": statuses.get(schema_refs[schema_name]),
                "groups": groups,
            }
        )

    extension_refs = {
        extension.ref
        for database in (comparison.source, comparison.target)
        for extension in database.extensions
    }
    extensions = [
        {
            "name": object_name(ref),
            "status": statuses.get(ref),
            "delta_ids": delta_ids_by_ref.get(ref, []),
        }
        for ref in sorted(extension_refs, key=object_key)
    ]
    return {
        "profile": session.selected_profile.name if session.selected_profile else None,
        "source_name": comparison.source.name,
        "target_name": comparison.target.name,
        "counts": change_counts(assessed),
        "changes": changes,
        "tree": tree,
        "extensions": extensions,
    }


def _side_json(snapshot: Database, target: ObjectRef) -> dict[str, object] | None:
    model = find_snapshot_object(snapshot, target)
    if model is None:
        return None
    return {
        "model": type(model).__name__,
        "rows": [list(row) for row in model_rows(model)],
    }


def diff_json(session: WebSession, delta_id: str) -> dict[str, object] | None:
    """Serialize one delta's details, snapshots, SQL, and neighboring IDs."""
    comparison = session.comparison
    if comparison is None:
        return None
    assessed = assess_deltas(comparison.deltas)
    selected = next(
        ((current_id, risk) for current_id, risk in assessed if current_id == delta_id),
        None,
    )
    if selected is None:
        return None

    delta_id, risk = selected
    delta = cast("Delta", risk.delta)
    source_model = find_snapshot_object(comparison.source, delta.target)
    target_model = find_snapshot_object(comparison.target, delta.target)
    # Snapshots are stored by profile role: the bundle changes the target
    # (current) database toward the source (desired) schema.
    rows = list(tree_rows("delta", delta))
    if target_model is not None:
        rows.extend(tree_rows("before definition", target_model))
    if source_model is not None:
        rows.extend(tree_rows("after definition", source_model))

    ids = [current_id for current_id, _risk in assessed]
    id_index = ids.index(delta_id)
    plan = session.migration_plan
    record = (
        next((item for item in plan.assessments if item.delta_id == delta_id), None)
        if plan is not None
        else None
    )
    forward_sql = (
        None
        if plan is None
        else [
            statement.sql
            for unit in plan.units
            for statement in unit.transaction_unit.statements
            if record is not None and statement.delta is record.assessment.delta
        ]
    )
    return {
        "delta_id": delta_id,
        "op": delta.op.value,
        "kind": delta.kind,
        "qualified_name": qualified_name(delta.target),
        "risk": risk.level.value,
        "reason": risk.reason,
        "side": {
            "source": _side_json(comparison.source, delta.target),
            "target": _side_json(comparison.target, delta.target),
        },
        "inline": list(inline_changes(delta, target_model, source_model)),
        "tree": [list(row) for row in rows],
        "forward_sql": forward_sql,
        "neighbours": {
            "previous": ids[id_index - 1] if id_index > 0 else None,
            "next": ids[id_index + 1] if id_index + 1 < len(ids) else None,
        },
        "all_ids": ids,
    }


def migration_json(session: WebSession) -> dict[str, object] | None:
    """Serialize generated SQL, checksums, and transaction-unit summaries."""
    plan = session.migration_plan
    rendered: RenderedBundle | None = session.rendered_bundle
    if plan is None or rendered is None:
        return None

    files = dict(rendered.files)
    up_sql = files["up.sql"]
    down_sql = files["down.sql"]
    return {
        "plan_id": plan.id,
        "slug": plan.slug,
        "overall_max_risk": plan.overall_max_risk.value if plan.overall_max_risk else None,
        "up_sql": up_sql.decode("utf-8"),
        "down_sql": down_sql.decode("utf-8"),
        "line_count": len(up_sql.decode("utf-8").splitlines()),
        "bytes": len(up_sql),
        "sha256": f"sha256:{sha256(up_sql).hexdigest()}",
        "units": [
            {
                "index": unit.index,
                "max_risk": unit.max_risk.value,
                "transactional": unit.transaction_unit.transactional,
                "delta_ids": list(unit.delta_ids),
                "statement_count": len(unit.transaction_unit.statements),
            }
            for unit in plan.units
        ],
        "written_path": (
            str(session.written_bundle_path) if session.written_bundle_path is not None else None
        ),
    }


def bundle_json(bundle: ValidatedBundle, path: Path) -> dict[str, object]:
    """Serialize validated bundle metadata without exposing execution secrets."""
    return {
        "path": str(path),
        "id": bundle.id,
        "slug": bundle.slug,
        "format_version": bundle.format_version,
        "overall_max_risk": bundle.overall_max_risk.value if bundle.overall_max_risk else None,
        "delta_count": bundle.delta_count,
        "units": [
            {
                "index": unit.index,
                "transactional": unit.transactional,
                "max_risk": unit.max_risk.value,
                "delta_ids": list(unit.delta_ids),
                "statements": [
                    {
                        "delta_id": statement.delta_id,
                        "start_line": statement.start_line,
                        "end_line": statement.end_line,
                        "sql": statement.sql,
                    }
                    for statement in unit.statements
                ],
            }
            for unit in bundle.units
        ],
        "has_blocked": has_blocked_unit(bundle),
        "has_destructive": has_destructive_unit(bundle),
    }


def event_json(event: ApplyEvent) -> dict[str, object]:
    """Serialize a typed apply event with its concrete event name."""
    return {"type": type(event).__name__, **_json_fields(asdict(event))}


def _json_fields(fields: dict[str, object]) -> dict[str, object]:
    return {
        name: list(value) if isinstance(value, tuple) else value for name, value in fields.items()
    }


def result_json(result: ApplyResult | None) -> dict[str, object] | None:
    """Serialize an optional safe apply result."""
    return _json_fields(asdict(result)) if result is not None else None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def history_json(runs: tuple[MigrationHistoryRun, ...]) -> list[dict[str, object]]:
    """Serialize read-only migration history with ISO 8601 timestamps."""
    return [
        {
            "bundle_id": run.bundle_id,
            "status": run.status,
            "started_at": run.started_at.isoformat(),
            "finished_at": _iso(run.finished_at),
            "up_sql_sha256": run.up_sql_sha256,
            "units": [
                {
                    "index": unit.index,
                    "status": unit.status,
                    "transactional": unit.transactional,
                    "started_at": _iso(unit.started_at),
                    "finished_at": _iso(unit.finished_at),
                    "failed_statement_index": unit.failed_statement_index,
                    "error_class": unit.error_class,
                    "sqlstate": unit.sqlstate,
                }
                for unit in run.units
            ],
        }
        for run in runs
    ]
