"""Object storage package for immutable source blueprints and generated assets."""

from src.storage.object_store import LocalObjectStore, StoredObject, get_object_store

__all__ = ["LocalObjectStore", "StoredObject", "get_object_store"]
