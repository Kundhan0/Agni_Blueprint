"""Immutable object storage abstraction for raw blueprints and derived outputs."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Optional

from config.settings import Settings, get_settings


@dataclass(frozen=True)
class StoredObject:
    backend: str
    relative_path: str
    absolute_path: Path
    sha256: str
    size_bytes: int


def sanitize_filename(filename: str) -> str:
    """Keep only safe filename characters while preserving extension."""
    name = Path(filename).name
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return sanitized or "blueprint"


class LocalObjectStore:
    """Stores original uploaded files immutably under data/raw/<format>/."""

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.raw_root = self.settings.LOCAL_RAW_DIR
        self.processed_root = self.settings.LOCAL_PROCESSED_DIR
        self.outputs_root = self.settings.LOCAL_OUTPUTS_DIR

    def save_raw_blueprint(
        self,
        blueprint_id: str,
        file_format: str,
        original_filename: str,
        content: bytes,
    ) -> StoredObject:
        """Persist raw blueprint bytes without modifying them. Never overwrites existing files."""
        sha256 = hashlib.sha256(content).hexdigest()
        safe_name = sanitize_filename(original_filename)
        format_dir = file_format.lower() if file_format.lower() in {
            "pdf", "png", "jpg", "jpeg", "dxf", "dwg", "svg", "ifc", "json"
        } else "other_formats"

        target_dir = self.raw_root / format_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        stored_filename = f"{blueprint_id}_{sha256[:12]}_{safe_name}"
        target_path = target_dir / stored_filename

        if target_path.exists():
            raise FileExistsError(f"Immutable raw object already exists: {target_path}")

        target_path.write_bytes(content)
        rel_path = f"{format_dir}/{stored_filename}"

        return StoredObject(
            backend="local",
            relative_path=rel_path,
            absolute_path=target_path.resolve(),
            sha256=sha256,
            size_bytes=len(content),
        )

    def resolve_raw_path(self, relative_path: str) -> Path:
        """Resolve a stored relative path safely inside raw_root."""
        candidate = (self.raw_root / relative_path).resolve()
        raw_root_resolved = self.raw_root.resolve()
        if raw_root_resolved not in candidate.parents and candidate != raw_root_resolved:
            raise ValueError("Invalid storage path traversal attempt.")
        return candidate

    def resolve_processed_path(self, path_str: str) -> Path:
        """Resolve a processed asset path safely inside processed_root."""
        candidate = Path(path_str)
        if not candidate.is_absolute():
            candidate = self.processed_root / candidate
        resolved = candidate.resolve()
        proc_root_resolved = self.processed_root.resolve()
        if proc_root_resolved not in resolved.parents and resolved != proc_root_resolved:
            raise ValueError("Invalid processed asset path traversal attempt.")
        return resolved


def get_object_store(settings: Optional[Settings] = None) -> LocalObjectStore:
    """Return configured object store (Stage 1 implements local immutable storage)."""
    cfg = settings or get_settings()
    if cfg.STORAGE_BACKEND not in {"local", "s3"}:
        raise ValueError(f"Unsupported STORAGE_BACKEND: {cfg.STORAGE_BACKEND}")
    return LocalObjectStore(cfg)
