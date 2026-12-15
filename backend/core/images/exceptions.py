"""Exceptions of the image package.

Every exception carries a stable machine-readable `code`, so the API can answer
with a precise error (and the French front end can translate it) instead of
one generic "invalid image" message.
"""


class ImageError(Exception):
    """Base class for everything this package raises on purpose."""

    code = "image_error"
    message = "Image processing failed."

    def __init__(self, message: str | None = None):
        super().__init__(message or self.message)


class InvalidImageError(ImageError, ValueError):
    """The uploaded file is not acceptable. The user can fix it (HTTP 4xx)."""

    code = "invalid_image"
    message = "The file is not a valid image."


class EmptyFileError(InvalidImageError):
    code = "empty_file"
    message = "The file is empty."


class FileTooLargeError(InvalidImageError):
    code = "file_too_large"
    message = "The file is too large."


class UnsupportedFormatError(InvalidImageError):
    code = "unsupported_format"
    message = "Unsupported file. Please upload a JPEG image."


class TooManyPixelsError(InvalidImageError):
    code = "too_many_pixels"
    message = "The image dimensions are too large."


class CorruptedImageError(InvalidImageError):
    code = "corrupted_image"
    message = "The image file is damaged or incomplete."


class StorageError(ImageError):
    """A file could not be written or deleted. Not the user's fault (HTTP 5xx)."""

    code = "storage_error"
    message = "A file could not be saved or deleted."