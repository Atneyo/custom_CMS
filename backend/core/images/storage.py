"""Thin storage facade. Paths are always relative to MEDIA_ROOT."""
from enum import Enum

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from .exceptions import StorageError

class DeleteStatus(Enum):
    DELETED = "deleted"
    MISSING = "missing"

def save(relative_path: str, data: bytes) -> str:
    """Store bytes and return the path actually used."""
    try:
        return default_storage.save(relative_path, ContentFile(data))
    except OSError as exc:
        raise StorageError() from exc


def delete(relative_path: str) -> None:
    """Delete a file and say what happened. Raises StorageError on I/O failure."""
    if not default_storage.exists(relative_path):
        return DeleteStatus.MISSING
    try:
        default_storage.delete(relative_path)
    except OSError as exc:  # permissions, locked file, disk error...
        raise StorageError(f"Could not delete {relative_path}") from exc
    return DeleteStatus.DELETED


def get_url(relative_path: str) -> str:
    return default_storage.url(relative_path)