"""Business logic for photos. Views call these functions, never the models directly."""
import logging
import uuid
from dataclasses import dataclass, field

from django.db import transaction

from core.images import storage
from core.images.exceptions import StorageError
from core.images.processing import process_image
from core.images.storage import DeleteStatus
from core.images.validators import read_limited

from .models import Photo

logger = logging.getLogger(__name__)


def create_photo(*, uploaded_file, title, description="", collections=()):
    """Validate and process an uploaded image, store it, create the Photo row.

    Raises an InvalidImageError subclass if the file is not an acceptable image.
    Nothing is written to disk or database in that case.
    """
    data = read_limited(uploaded_file)
    processed = process_image(data)  # raises before anything is stored

    # We choose every file name ourselves: the client's name is never used.
    folder = uuid.uuid4().hex
    written = []  # paths already stored, to clean up if something fails
    try:
        original_path = storage.save(
            f"originals/{folder}.{processed.original_extension}", data
        )
        written.append(original_path)
        thumb_path = storage.save(
            f"public/{folder}/thumb.webp", processed.variants["thumb"]
        )
        written.append(thumb_path)
        medium_path = storage.save(
            f"public/{folder}/medium.webp", processed.variants["medium"]
        )
        written.append(medium_path)

        with transaction.atomic():
            photo = Photo.objects.create(
                title=title,
                description=description,
                original_path=original_path,
                thumb_path=thumb_path,
                medium_path=medium_path,
                width=processed.width,
                height=processed.height,
            )
            photo.collections.set(collections)
    except Exception:
        _remove_quietly(written)  # never hide the original error
        raise
    return photo


@dataclass
class DeletionReport:
    """What happened to the files of a deleted photo."""

    deleted: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # row had a path, file was gone
    failed: list[str] = field(default_factory=list)   # file exists but could not be removed

    @property
    def has_problems(self) -> bool:
        return bool(self.missing or self.failed)


def delete_photo(photo) -> DeletionReport:
    """Delete the row first, then the files, and report what happened.

    The photo is always removed from the site, even when a file problem occurs:
    the caller decides how to tell the user (e.g. a warning in the API answer).
    """
    paths = [p for p in (photo.original_path, photo.thumb_path, photo.medium_path) if p]
    photo.delete()

    report = DeletionReport()
    for path in paths:
        try:
            status = storage.delete(path)
        except StorageError:
            logger.exception("Could not delete file %s", path)
            report.failed.append(path)
            continue
        if status is DeleteStatus.DELETED:
            report.deleted.append(path)
        else:
            logger.warning("File already missing while deleting a photo: %s", path)
            report.missing.append(path)
    return report


def _remove_quietly(paths):
    for path in paths:
        try:
            storage.delete(path)
        except StorageError:
            logger.exception("Cleanup failed for %s", path)