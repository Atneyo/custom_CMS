import tempfile
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from apps.gallery import services
from apps.gallery.models import Collection, Photo
from core.images import storage
from core.images.exceptions import InvalidImageError, StorageError
from core.images.tests import helpers


def make_upload(name="holiday.jpg"):
    data = helpers.to_bytes(helpers.with_exif(helpers.solid(800, 600)))
    return SimpleUploadedFile(name, data, content_type="image/jpeg")


class MediaFolderTestCase(TestCase):
    def setUp(self):
        # Write files in a throw-away folder, never in the real media/
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name)
        override.enable()
        self.addCleanup(override.disable)
        self.media_root = Path(tmp.name)


class CreatePhotoTests(MediaFolderTestCase):
    def test_create_photo_stores_files_and_row(self):
        collection = Collection.objects.create(name="Trip", slug="trip")
        photo = services.create_photo(
            uploaded_file=make_upload(), title="Beach", collections=[collection]
        )
        for path in (photo.original_path, photo.thumb_path, photo.medium_path):
            self.assertTrue((self.media_root / path).exists())
        self.assertTrue(photo.original_path.startswith("originals/"))
        self.assertTrue(photo.thumb_path.startswith("public/"))
        self.assertNotIn("holiday", photo.original_path)  # client name never used
        self.assertEqual((photo.width, photo.height), (800, 600))
        self.assertEqual(list(photo.collections.all()), [collection])

    def test_portrait_photo_is_stored_as_portrait(self):
        data = helpers.to_bytes(helpers.solid(600, 800))
        photo = services.create_photo(
            uploaded_file=SimpleUploadedFile("p.jpg", data), title="Portrait"
        )
        self.assertGreater(photo.height, photo.width)

    def test_public_files_contain_no_metadata(self):
        photo = services.create_photo(uploaded_file=make_upload(), title="Beach")
        for path in (photo.thumb_path, photo.medium_path):
            self.assertNotIn(b"SecretCameraMaker", (self.media_root / path).read_bytes())

    def test_a_spoofed_name_cannot_choose_the_stored_name(self):
        data = helpers.to_bytes(helpers.solid())
        evil = SimpleUploadedFile("../../evil.php.jpg", data, content_type="text/html")
        photo = services.create_photo(uploaded_file=evil, title="x")
        self.assertNotIn("evil", photo.original_path)
        self.assertNotIn("..", photo.original_path)
        self.assertTrue(photo.original_path.endswith(".jpg"))  # detected from content

    def test_invalid_upload_creates_nothing(self):
        bad = SimpleUploadedFile("evil.jpg", b"not an image")
        with self.assertRaises(InvalidImageError):
            services.create_photo(uploaded_file=bad, title="Bad")
        self.assertEqual(Photo.objects.count(), 0)
        self.assertEqual(list(self.media_root.rglob("*")), [])

    def test_files_are_removed_if_the_database_write_fails(self):
        with mock.patch.object(Photo.objects, "create", side_effect=RuntimeError("db down")):
            with self.assertRaisesRegex(RuntimeError, "db down"):
                services.create_photo(uploaded_file=make_upload(), title="x")
        self.assertEqual([p for p in self.media_root.rglob("*") if p.is_file()], [])

    def test_cleanup_failure_does_not_hide_the_original_error(self):
        with mock.patch.object(Photo.objects, "create", side_effect=RuntimeError("db down")), \
             mock.patch("apps.gallery.services.storage.delete", side_effect=StorageError), \
             mock.patch("apps.gallery.services.logger.exception"):
            with self.assertRaisesRegex(RuntimeError, "db down"):  # not StorageError
                services.create_photo(uploaded_file=make_upload(), title="x")


class DeletePhotoTests(MediaFolderTestCase):
    def test_delete_removes_files_and_reports_them(self):
        photo = services.create_photo(uploaded_file=make_upload(), title="Beach")
        paths = [photo.original_path, photo.thumb_path, photo.medium_path]
        report = services.delete_photo(photo)
        self.assertEqual(Photo.objects.count(), 0)
        self.assertEqual(sorted(report.deleted), sorted(paths))
        self.assertFalse(report.has_problems)
        for path in paths:
            self.assertFalse((self.media_root / path).exists())

    def test_delete_warns_when_a_file_was_already_missing(self):
        photo = services.create_photo(uploaded_file=make_upload(), title="Beach")
        (self.media_root / photo.thumb_path).unlink()
        report = services.delete_photo(photo)
        self.assertEqual(Photo.objects.count(), 0)  # the photo itself is gone anyway
        self.assertEqual(report.missing, [photo.thumb_path])
        self.assertEqual(len(report.deleted), 2)
        self.assertTrue(report.has_problems)

    def test_delete_warns_when_a_file_cannot_be_removed(self):
        photo = services.create_photo(uploaded_file=make_upload(), title="Beach")
        real_delete = storage.delete

        def flaky(path):
            if path == photo.original_path:
                raise StorageError
            return real_delete(path)

        with mock.patch("apps.gallery.services.storage.delete", side_effect=flaky):
            report = services.delete_photo(photo)
        self.assertEqual(report.failed, [photo.original_path])
        self.assertTrue(report.has_problems)
        self.assertEqual(Photo.objects.count(), 0)

    def test_photo_without_files_deletes_cleanly(self):
        # e.g. created from the Django admin, which has no image pipeline
        photo = Photo.objects.create(title="Bare")
        report = services.delete_photo(photo)
        self.assertFalse(report.has_problems)
        self.assertEqual(report.deleted, [])

    def test_deleting_a_collection_keeps_the_photos(self):
        collection = Collection.objects.create(name="Trip", slug="trip")
        photo = services.create_photo(
            uploaded_file=make_upload(), title="Beach", collections=[collection]
        )
        collection.delete()
        self.assertTrue(Photo.objects.filter(pk=photo.pk).exists())