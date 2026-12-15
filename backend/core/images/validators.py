"""Validation helpers for uploaded images. Nothing here trusts the client."""
import pyvips

from .exceptions import (
    EmptyFileError,
    FileTooLargeError,
    TooManyPixelsError,
    UnsupportedFormatError,
)

MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB
MAX_PIXELS = 160_000_000             # 160 megapixels

# Loader detected by libvips from the file CONTENT -> extension of the stored original.
# The file name and the Content-Type sent by the client are never used.
ALLOWED_LOADERS = {
    "jpegload_buffer": "jpg",
    # "pngload_buffer": "png",
    # "webpload_buffer": "webp",
    # iPhone HEIC photos: uncomment ONLY after testing with a real iPhone file
    # (also unblock VipsForeignLoadHeif in processing.configure_libvips).
    # "heifload_buffer": "heic",
}

def read_limited(file) -> bytes:
    """Read an uploaded file, refusing anything larger than MAX_UPLOAD_BYTES.

    Reads one byte more than the limit so we can detect oversized files
    without loading them entirely in memory.
    """
    data = file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise EmptyFileError()
    if len(data) > MAX_UPLOAD_BYTES:
        raise FileTooLargeError()
    return data


def check_image_header(image: "pyvips.Image") -> str:
    """Check format and dimensions from the header only (cheap, no pixel decoding).

    Returns the extension to use for the stored original.
    """
    try:
        loader = image.get("vips-loader")
    except pyvips.Error as exc:
        raise UnsupportedFormatError() from exc
    if loader not in ALLOWED_LOADERS:
        raise UnsupportedFormatError()
    if image.width * image.height > MAX_PIXELS:
        raise TooManyPixelsError()
    return ALLOWED_LOADERS[loader]