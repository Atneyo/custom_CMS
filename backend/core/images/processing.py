"""Image pipeline (pyvips/libvips): validate, rotate, convert to sRGB,
strip metadata, resize and encode to WebP."""
import logging
from dataclasses import dataclass

import pyvips

from . import validators
from .exceptions import (
    CorruptedImageError,
    ImageError,
    UnsupportedFormatError,
)

logger = logging.getLogger(__name__)

# Keep it ordered from the largest to the smallest: each version is built from
# the previous one, so the original is decoded only once. "medium" is required.
VARIANTS = {"medium": 2048, "thumb": 600}
JPEG_QUALITY = 90


def configure_libvips() -> None:
    """Lock libvips down to the formats we accept. Called once at import."""
    # 1. Block every loader libvips flags as "untrusted" (ImageMagick, PDF, ...).
    pyvips.block_untrusted_set(True)
    # 2. Allow-list: block ALL loaders, then re-enable only the ones we need.
    pyvips.operation_block_set("VipsForeignLoad", True)
    for name in ("VipsForeignLoadJpeg", "VipsForeignLoadPng", "VipsForeignLoadWebp"):
        pyvips.operation_block_set(name, False)
    # 3. Do not keep processed images in libvips' operation cache.
    pyvips.cache_set_max(0)


configure_libvips()


@dataclass(frozen=True)
class ProcessedImage:
    variants: dict[str, bytes]  # version name -> WebP bytes
    width: int                  # dimensions of the "medium" version
    height: int
    original_extension: str     # detected from content, not from the file name


def process_image(data: bytes) -> ProcessedImage:
    """Turn raw uploaded bytes into clean WebP versions.

    Raises InvalidImageError for anything that is not an acceptable image.
    """
    extension = _inspect(data)
    try:
        variants, width, height = _render(data)
    except ImageError:
        raise
    except Exception as exc:
        # Decoders can fail in many ways on hostile or corrupted input.
        # The caller only needs to know "invalid image".
        logger.info("Rejected upload (decoding): %s", exc)
        raise CorruptedImageError() from exc

    return ProcessedImage(variants, width, height, extension)


def _inspect(data: bytes) -> str:
    """Read the header only: real format and dimensions."""
    try:
        image = pyvips.Image.new_from_buffer(data, "", access="sequential")
        return validators.check_image_header(image)
    except ImageError:
        raise
    except Exception as exc:
        logger.info("Rejected upload (header): %s", exc)
        raise UnsupportedFormatError() from exc


def _render(data: bytes) -> tuple[dict[str, bytes], int, int]:
    """Decode, rotate, convert to sRGB, resize (never enlarge), encode to WebP."""
    # fail_on="error": a corrupted or truncated file raises instead of silently
    # producing a half-grey picture. (thumbnail_buffer ignores this option, which
    # is why we open the image first and use thumbnail_image.)
    image = pyvips.Image.new_from_buffer(
        data, "", access="sequential", fail_on="error"
    )
    largest = max(VARIANTS.values())
    image = image.thumbnail_image(
        largest,
        height=largest,
        size="down",            # never enlarge small images
        export_profile="srgb",  # embedded ICC profile -> sRGB (no dull colours)
        import_profile="srgb",  # assumed profile when the file has none
    )                           # EXIF orientation is applied by default
    if image.interpretation != "srgb":
        image = image.colourspace("srgb")  # e.g. greyscale -> sRGB
    # Pixels are decoded here, once. Corrupted files fail at this line.
    image = image.copy_memory()

    variants, dimensions = {}, {}
    for name, size in VARIANTS.items():
        # Built from the in-memory image: cheap, and already rotated and in sRGB.
        version = image.thumbnail_image(size, height=size, size="down")
        dimensions[name] = (version.width, version.height)
        # strip=True drops ALL metadata (EXIF, GPS, XMP, ICC): nothing is written.
        variants[name] = version.jpegsave_buffer(Q=JPEG_QUALITY, strip=True, interlace=True, optimize_coding=True, subsample_mode="off")
    width, height = dimensions["medium"]
    return variants, width, height