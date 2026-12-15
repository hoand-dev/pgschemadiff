"""Canonical schema fingerprints."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.database import Database


def schema_fingerprint(database: Database) -> str:
    """Return a SHA-256 fingerprint for the schema snapshot.

    Excludes the database name and physical column order: ADD COLUMN appends
    and DROP COLUMN leaves attnum gaps, so a migrated database can hold the
    same columns in another order (the comparator ignores it too).
    """
    snapshot = database.model_dump(mode="json")
    snapshot.pop("name")
    for schema in snapshot["schemas"]:
        for table in schema["tables"]:
            for column in table["columns"]:
                column.pop("position")
            table["columns"].sort(key=lambda column: column["name"])
    canonical = json.dumps(
        snapshot,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return f"sha256:{sha256(canonical).hexdigest()}"
