"""Load profiles từ YAML file."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from domain.models import Profile


class ProfileLoader:
    """Đọc và parse profiles.yaml."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path

    def load(self) -> list[Profile]:
        """Load tất cả profiles từ file."""
        if not self.config_path.exists():
            return []

        with self.config_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not data or "profiles" not in data:
            return []

        return [Profile.model_validate(p) for p in data["profiles"]]

    def save(self, profiles: list[Profile]) -> None:
        """Ghi lại danh sách profiles xuống YAML."""
        payload = {
            "profiles": [p.model_dump() for p in profiles],
        }
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.config_path.parent, delete=False
            ) as f:
                temp_path = Path(f.name)
                yaml.safe_dump(payload, f, sort_keys=False, allow_unicode=True)
            os.replace(temp_path, self.config_path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
