import tempfile
from unittest import mock

from django.test import SimpleTestCase, override_settings

from core.images import storage
from core.images.exceptions import StorageError
from core.images.storage import DeleteStatus


class StorageTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name)
        override.enable()
        self.addCleanup(override.disable)

    def test_delete_reports_deleted(self):
        path = storage.save("public/x/a.webp", b"data")
        self.assertEqual(storage.delete(path), DeleteStatus.DELETED)

    def test_delete_reports_missing_file(self):
        self.assertEqual(storage.delete("public/nope/a.webp"), DeleteStatus.MISSING)

    def test_delete_raises_storage_error_on_io_failure(self):
        path = storage.save("public/x/a.webp", b"data")
        with mock.patch("core.images.storage.default_storage.delete", side_effect=PermissionError):
            with self.assertRaises(StorageError):
                storage.delete(path)