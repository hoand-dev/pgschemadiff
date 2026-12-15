# API Reference

Complete reference for all public classes and methods in pgschemadiff.

---

## Domain Models — `domain/models/profile.py`

### `ConnectionInfo`

Immutable (frozen) Pydantic model representing a connection to a single PostgreSQL database.

```python
class ConnectionInfo(BaseModel):
    model_config = {"frozen": True}

    host: str
    port: int = 5432
    database: str
    user: str
    password: str = ""
```

**Methods**

| Method | Return | Description |
|--------|--------|-------------|
| `display() -> str` | `"postgres://user@host:port/db"` | URL without password — safe for display |
| `dsn() -> str` | `"postgresql://user:pass@host:port/db"` | Full DSN for psycopg; omits `:password` if empty |

**Example**

```python
from domain.models import ConnectionInfo

conn = ConnectionInfo(host="localhost", port=5432, database="app_dev", user="henrik")
conn.display()  # "postgres://henrik@localhost:5432/app_dev"
conn.dsn()      # "postgresql://henrik@localhost:5432/app_dev"
```

---

### `Profile`

Immutable (frozen) Pydantic model representing a source → target comparison pair.

```python
class Profile(BaseModel):
    model_config = {"frozen": True}

    name: str
    source: ConnectionInfo
    target: ConnectionInfo
    schemas: list[str] = ["public"]
    ignore_patterns: list[str] = []
    mode: str = "schema-only"
```

**Fields**

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | `str` | required | Human-readable label shown in the list |
| `source` | `ConnectionInfo` | required | The "before" database to compare from |
| `target` | `ConnectionInfo` | required | The "after" database to compare against |
| `schemas` | `list[str]` | `["public"]` | Schemas to include in the diff |
| `ignore_patterns` | `list[str]` | `[]` | Case-insensitive shell globs matched against each object's short name (e.g. `"temp_*"`). Rename deltas match either old or new short name. Patterns do not cascade to parent or child objects. |
| `mode` | `str` | `"schema-only"` | Web profile comparison supports only `"schema-only"`. |

**Methods**

| Method | Return | Description |
|--------|--------|-------------|
| `summary() -> str` | `"src_host / tgt_host"` | One-line summary for the list view |

**Example**

```python
from domain.models import ConnectionInfo, Profile

profile = Profile(
    name="dev → staging",
    source=ConnectionInfo(host="localhost", database="app_dev", user="dev"),
    target=ConnectionInfo(host="staging.db.local", database="app", user="app"),
    schemas=["public", "billing"],
    ignore_patterns=["temp_*"],
)
profile.summary()  # "localhost / staging.db.local"
```

In web profile comparisons, `ignore_patterns` use case-insensitive shell-style
globs over each changed object's short name, independent of schema. Rename
deltas are excluded when either the old or new short name matches. Matching an
object does not exclude its parent or children.

---

## Infrastructure — `infrastructure/config/yaml_loader.py`

### `ProfileLoader`

Reads and writes profiles from/to a YAML file.

```python
class ProfileLoader:
    def __init__(self, config_path: Path) -> None: ...
    def load(self) -> list[Profile]: ...
    def save(self, profiles: list[Profile]) -> None: ...
```

**Constructor**

| Parameter | Type | Description |
|-----------|------|-------------|
| `config_path` | `Path` | Absolute or relative path to `profiles.yaml` |

**Methods**

#### `load() -> list[Profile]`

Reads the YAML file and returns all profiles. Returns `[]` if the file doesn't exist
or has no `profiles` key. Validates each entry with `Profile.model_validate()`; an
invalid entry raises `ProfileLoadError` naming its position, profile name, and first
invalid field, never the submitted values.

```python
from pathlib import Path
from infrastructure.config.yaml_loader import ProfileLoader

loader = ProfileLoader(Path("profiles.yaml"))
profiles = loader.load()   # list[Profile], empty list if file missing
```

#### `save(profiles: list[Profile]) -> None`

Serialises the profile list back to YAML using
`yaml.safe_dump(..., sort_keys=False, allow_unicode=True)`. Creates parent
directories if needed, writes to a uniquely named temporary file beside the
configuration file, then atomically replaces the configuration with
`os.replace`. If saving fails, the temporary file is removed and the original
configuration remains intact. The file is regenerated from the models, so YAML
comments and custom key order are not preserved.

```python
loader.save(profiles)   # overwrites config_path with updated data
```

**YAML format**

```yaml
profiles:
  - name: dev → staging
    source:
      host: localhost
      port: 5432
      database: app_dev
      user: henrik
      password: ""
    target:
      host: staging.db.local
      port: 5432
      database: app
      user: app
      password: ""
    schemas: [public, billing, audit]
    ignore_patterns: ["temp_*", "_migrations"]
    mode: schema-only
```

---

## Web CLI entry point — `pgsd web`

The default `pgsd` command launches the TUI. Start the local web UI with:

```sh
uv run pgsd web --config PATH
pgsd web --config PATH                    # after install
pgschemadiff web --config PATH            # equivalent console-script alias
```

**CLI arguments**

| Argument | Alias | Description |
|----------|-------|-------------|
| `--config PATH` | `-c PATH` | Explicit path to `profiles.yaml` |

**Config path resolution order**

1. `--config` / `-c` CLI argument
2. `$PGSCHEMADIFF_CONFIG` environment variable
3. `./config/profiles.yaml` (local dev directory layout)
4. `$XDG_CONFIG_HOME/pgschemadiff/profiles.yaml`
5. `~/.config/pgschemadiff/profiles.yaml`

---

## Application port — `MigrationWriter`

`MigrationWriter` is the synchronous output port in
`application/migration/ports.py`.

```python
from pathlib import Path
from typing import Protocol

from application.migration.model import MigrationPlan


class MigrationWriter(Protocol):
    def write(self, plan: MigrationPlan, output_dir: Path) -> Path: ...
```

The writer returns the created bundle directory. Implementations publish the
bundle atomically, never overwrite an existing bundle, and raise
`MigrationError` when an I/O operation fails.
