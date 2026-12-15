"""Helpers building test images in memory with pyvips (no files needed)."""
import pyvips


def solid(width=200, height=100, bands=3, color=None):
    """A flat-colour image."""
    color = color or [200, 60, 60, 255][:bands]
    image = pyvips.Image.black(width, height, bands=bands).new_from_image(color)
    return image.copy(interpretation="srgb" if bands >= 3 else "b-w")


def noisy(width=1200, height=800):
    """A noisy RGB image: compresses badly, so truncating it loses real pixels."""
    def band():
        return pyvips.Image.gaussnoise(width, height, sigma=40, mean=128)
    rgb = band().bandjoin([band(), band()]).cast("uchar")
    return rgb.copy(interpretation="srgb")


def to_bytes(image, suffix=".jpg", **options):
    return image.write_to_buffer(suffix, **options)


def with_exif(image, orientation=None):
    """Attach recognisable EXIF text (and optional orientation) to an image."""
    image = image.copy()
    image.set_type(pyvips.GValue.gstr_type, "exif-ifd0-Make",
                   "SecretCameraMaker (Ascii, 18 components, 18 bytes)")
    image.set_type(pyvips.GValue.gstr_type, "exif-ifd0-Artist",
                   "SecretPhotographer (Ascii, 19 components, 19 bytes)")
    if orientation:
        image.set_type(pyvips.GValue.gint_type, "orientation", orientation)
    return image


def open_bytes(data):
    return pyvips.Image.new_from_buffer(data, "")