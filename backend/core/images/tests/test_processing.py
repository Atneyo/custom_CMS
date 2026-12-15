import io
from unittest import mock

import pyvips
from django.test import SimpleTestCase

from core.images import validators
from core.images.exceptions import (
    CorruptedImageError,
    EmptyFileError,
    FileTooLargeError,
    InvalidImageError,
    TooManyPixelsError,
    UnsupportedFormatError,
)
from core.images.processing import VARIANTS, process_image

from . import helpers

MEDIUM, THUMB = VARIANTS["medium"], VARIANTS["thumb"]


class ProcessImageTests(SimpleTestCase):
    def variant(self, processed, name):
        return helpers.open_bytes(processed.variants[name])

    def test_generates_webp_variants(self):
        processed = process_image(helpers.to_bytes(helpers.solid(4000, 3000)))
        medium, thumb = self.variant(processed, "medium"), self.variant(processed, "thumb")
        self.assertEqual(medium.get("vips-loader"), "jpegload_buffer")
        self.assertEqual(max(medium.width, medium.height), MEDIUM)
        self.assertEqual(max(thumb.width, thumb.height), THUMB)
        self.assertEqual((processed.width, processed.height), (medium.width, medium.height))
        self.assertEqual(processed.original_extension, "jpg")

    def test_landscape_portrait_and_square_keep_their_ratio(self):
        for size in [(4000, 3000), (3000, 4000), (3500, 3500), (6000, 1500)]:
            with self.subTest(size=size):
                processed = process_image(helpers.to_bytes(helpers.solid(*size)))
                for name, longest in VARIANTS.items():
                    img = self.variant(processed, name)
                    self.assertEqual(max(img.width, img.height), longest)
                    # same aspect ratio as the original, within rounding
                    self.assertAlmostEqual(img.width / img.height, size[0] / size[1], delta=0.004)
                orientation_in = size[0] >= size[1]
                self.assertEqual(processed.width >= processed.height, orientation_in)

    def test_small_image_is_not_enlarged(self):
        processed = process_image(helpers.to_bytes(helpers.solid(100, 80)))
        for name in VARIANTS:
            img = self.variant(processed, name)
            self.assertEqual((img.width, img.height), (100, 80))

    def test_exif_metadata_is_removed(self):
        data = helpers.to_bytes(helpers.with_exif(helpers.solid()))
        self.assertIn(b"SecretCameraMaker", data)  # sanity check: the input has it
        processed = process_image(data)
        for name, variant_bytes in processed.variants.items():
            fields = self.variant(processed, name).get_fields()
            self.assertNotIn("exif-data", fields)
            self.assertNotIn("icc-profile-data", fields)
            self.assertNotIn(b"SecretCameraMaker", variant_bytes)
            self.assertNotIn(b"SecretPhotographer", variant_bytes)

    def test_exif_rotation_gives_portrait_in_every_variant(self):
        # Stored as landscape 3000x2000 with "rotate 90 degrees" (typical phone photo)
        data = helpers.to_bytes(helpers.with_exif(helpers.solid(3000, 2000), orientation=6))
        processed = process_image(data)
        self.assertGreater(processed.height, processed.width)
        for name in VARIANTS:
            img = self.variant(processed, name)
            self.assertGreater(img.height, img.width, name)

    def test_cmyk_jpeg_is_converted_to_srgb(self):
        data = helpers.to_bytes(helpers.solid().colourspace("cmyk"))
        medium = self.variant(process_image(data), "medium")
        self.assertEqual((medium.bands, medium.interpretation), (3, "srgb"))

    def test_greyscale_is_converted_to_srgb(self):
        data = helpers.to_bytes(helpers.solid(100, 100, bands=1, color=[128]))
        medium = self.variant(process_image(data), "medium")
        self.assertEqual((medium.bands, medium.interpretation), (3, "srgb"))


class FidelityTests(SimpleTestCase):
    """Nothing in the pipeline may distort, flip or recolour the picture."""

    # A picture as it must be DISPLAYED: 4 columns x 3 rows of distinct colours.
    COLORS = [
        [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)],
        [(255, 0, 255), (0, 255, 255), (255, 128, 0), (128, 0, 255)],
        [(10, 10, 10), (120, 120, 120), (250, 250, 250), (0, 128, 64)],
    ]
    COLS, ROWS = 4, 3

    @staticmethod
    def _display_position(orientation, r, c, w, h):
        """EXIF specification: where stored pixel (r, c) of a w x h image is displayed."""
        return {
            1: (c, r), 2: (w - 1 - c, r), 3: (w - 1 - c, h - 1 - r), 4: (c, h - 1 - r),
            5: (r, c), 6: (h - 1 - r, c), 7: (h - 1 - r, w - 1 - c), 8: (r, w - 1 - c),
        }[orientation]

    def _stored_image(self, orientation):
        """Build the file a camera would store for this EXIF orientation."""
        w, h = (self.COLS, self.ROWS) if orientation <= 4 else (self.ROWS, self.COLS)
        grid = [[None] * w for _ in range(h)]
        for r in range(h):
            for c in range(w):
                x, y = self._display_position(orientation, r, c, w, h)
                grid[r][c] = self.COLORS[y][x]
        bands = [
            pyvips.Image.new_from_array([[px[b] for px in row] for row in grid])
            for b in range(3)
        ]
        image = bands[0].bandjoin(bands[1:]).cast("uchar").copy(interpretation="srgb")
        image = image.resize(60, kernel="nearest").copy()  # big flat cells
        image.set_type(pyvips.GValue.gint_type, "orientation", orientation)
        return image

    def test_every_exif_orientation_gives_the_same_upright_picture(self):
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                data = helpers.to_bytes(self._stored_image(orientation), Q=95)
                result = helpers.open_bytes(process_image(data).variants["medium"])
                self.assertGreater(result.width, result.height)  # displayed as 4x3
                cell_w, cell_h = result.width / self.COLS, result.height / self.ROWS
                for y in range(self.ROWS):
                    for x in range(self.COLS):
                        pixel = result.getpoint(int(x * cell_w + cell_w / 2),
                                                int(y * cell_h + cell_h / 2))[:3]
                        expected = self.COLORS[y][x]
                        self.assertLessEqual(
                            max(abs(a - b) for a, b in zip(pixel, expected)), 12,
                            f"cell ({x},{y}): got {pixel}, expected {expected}",
                        )

    def test_resizing_keeps_the_aspect_ratio_on_real_camera_sizes(self):
        sizes = [(6000, 4000), (4032, 3024), (3024, 4032), (8256, 5504),
                 (11648, 8736), (12000, 3000), (30000, 3000)]
        for width, height in sizes:
            with self.subTest(size=(width, height)):
                processed = process_image(helpers.to_bytes(helpers.solid(width, height)))
                for name in VARIANTS:
                    version = helpers.open_bytes(processed.variants[name])
                    drift = abs((version.width / version.height) / (width / height) - 1)
                    self.assertLess(drift, 0.003)  # under 0.3%: pure pixel rounding

    def _assert_neutral_and_same_tone(self, data, label):
        result = helpers.open_bytes(process_image(data).variants["medium"])
        self.assertGreaterEqual(result.width, 256)
        for x in range(256):
            r, g, b = result.getpoint(x, 32)[:3]
            self.assertLessEqual(max(abs(r - g), abs(g - b)), 2, f"{label}: tint at {x}")
            self.assertLessEqual(abs(g - x), 3, f"{label}: tone shifted at {x}")

    def _grey_ramp(self, bands=3):
        grey = pyvips.Image.xyz(256, 64)[0].cast("uchar")
        image = grey if bands == 1 else grey.bandjoin([grey, grey])
        return image.copy(interpretation="b-w" if bands == 1 else "srgb")

    def test_black_and_white_stays_black_and_white(self):
        self._assert_neutral_and_same_tone(
            helpers.to_bytes(self._grey_ramp(bands=1), Q=95), "1-band greyscale JPEG")
        self._assert_neutral_and_same_tone(
            helpers.to_bytes(self._grey_ramp(bands=3), Q=95), "RGB JPEG with R=G=B")

    def test_wide_gamut_profile_is_converted_without_tint_or_tone_shift(self):
        p3 = self._grey_ramp().icc_export(output_profile="p3")  # values expressed in Display P3
        data = p3.jpegsave_buffer(Q=95, profile="p3")
        self._assert_neutral_and_same_tone(data, "neutral ramp tagged Display P3")

    def test_toned_images_keep_their_tint(self):
        toned = (self._grey_ramp() * [1.0, 0.85, 0.65]).cast("uchar").copy(interpretation="srgb")
        result = helpers.open_bytes(process_image(helpers.to_bytes(toned, Q=95)).variants["medium"])
        r, g, b = result.getpoint(200, 32)[:3]
        self.assertGreater(r - b, 40)  # sepia: red clearly above blue (input is 200 vs 130)

    def test_colours_are_not_shifted(self):
        samples = [(220, 30, 30), (30, 180, 60), (30, 60, 210), (224, 172, 150), (110, 160, 220)]
        for colour in samples:
            with self.subTest(colour=colour):
                image = helpers.solid(300, 300, color=list(colour))
                result = helpers.open_bytes(
                    process_image(helpers.to_bytes(image, Q=95)).variants["medium"])
                pixel = result.getpoint(150, 150)[:3]
                self.assertLessEqual(max(abs(a - b) for a, b in zip(pixel, colour)), 4)


class RejectionTests(SimpleTestCase):
    def test_garbage_is_unsupported(self):
        with self.assertRaises(UnsupportedFormatError):
            process_image(b"this is not an image")

    def test_fake_jpeg_is_rejected(self):
        with self.assertRaises(InvalidImageError):  # valid JPEG signature + garbage
            process_image(b"\xff\xd8\xff\xe0" + b"garbage" * 50)

    def test_truncated_files_are_corrupted(self):
        suffix = ".jpg"
        data = helpers.to_bytes(helpers.noisy(), suffix)
        with self.subTest(suffix=suffix), self.assertRaises(CorruptedImageError):
            process_image(data[: len(data) // 2])

    def test_formats_outside_the_allow_list_are_unsupported(self):
        image = helpers.solid()
        samples = {
            "gif": helpers.to_bytes(image, ".gif"),
            "tiff": helpers.to_bytes(image, ".tif"),
            "avif": image.heifsave_buffer(compression="av1"),
            "svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9">'
                   b"<script>alert(1)</script></svg>",
        }
        for name, data in samples.items():
            with self.subTest(format=name), self.assertRaises(UnsupportedFormatError):
                process_image(data)

    def test_too_many_pixels_is_refused_from_the_header(self):
        data = helpers.to_bytes(helpers.solid(200, 100))
        with mock.patch.object(validators, "MAX_PIXELS", 1000):
            with self.assertRaises(TooManyPixelsError):
                process_image(data)

    def test_a_102_megapixel_medium_format_jpeg_is_accepted(self):
        data = helpers.to_bytes(helpers.solid(11648, 8736))  # Fujifilm GFX100 size
        processed = process_image(data)
        self.assertEqual(max(processed.width, processed.height), MEDIUM)

    def test_every_rejection_has_a_stable_code(self):
        codes = {
            cls.code
            for cls in (EmptyFileError, FileTooLargeError, UnsupportedFormatError,
                        TooManyPixelsError, CorruptedImageError)
        }
        self.assertEqual(
            codes,
            {"empty_file", "file_too_large", "unsupported_format",
             "too_many_pixels", "corrupted_image"},
        )
        self.assertTrue(issubclass(CorruptedImageError, InvalidImageError))


class ReadLimitedTests(SimpleTestCase):
    def test_rejects_oversized_upload(self):
        with mock.patch.object(validators, "MAX_UPLOAD_BYTES", 10):
            with self.assertRaises(FileTooLargeError):
                validators.read_limited(io.BytesIO(b"x" * 100))

    def test_rejects_empty_file(self):
        with self.assertRaises(EmptyFileError):
            validators.read_limited(io.BytesIO(b""))