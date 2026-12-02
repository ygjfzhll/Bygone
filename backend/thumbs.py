"""Thumbnail cache shared by the scanner (pre-generation) and the media API.

Filenames are keyed by path + mtime + width, so editing or replacing an original
invalidates its preview automatically. JPEGs are decoded at a reduced scale via
Pillow's draft(), which is what makes pre-generating hundreds of previews cheap.
"""

import hashlib
import os

from PIL import Image, ImageOps

THUMB_DIR = os.path.join("storage", "thumbs")
THUMB_WIDTHS = (240, 480, 960)

# Only the grid size is pre-generated during a scan; larger sizes stay lazy.
PREWARM_WIDTH = 240


def nearest_width(requested):
    try:
        value = int(requested)
    except (TypeError, ValueError):
        value = 480
    return min(THUMB_WIDTHS, key=lambda width: abs(width - value))


def cache_path(path, width):
    try:
        stamp = int(os.path.getmtime(path))
    except OSError:
        return None
    token = hashlib.sha1(("%s|%s|%s" % (path, stamp, width)).encode("utf-8")).hexdigest()[:24]
    return os.path.join(THUMB_DIR, token + ".jpg")


def build(path, targets):
    """targets: list of (width, absolute file path). One decode for all sizes."""
    os.makedirs(THUMB_DIR, exist_ok=True)
    largest = max(width for width, _ in targets)
    with Image.open(path) as image:
        # Ask libjpeg to decode at a fraction of the original size: a 2400px
        # photo becomes a ~300px decode, which is several times faster.
        try:
            image.draft("RGB", (largest * 2, largest * 2))
        except Exception:
            pass
        image = ImageOps.exif_transpose(image)
        image.thumbnail((largest, largest * 4), Image.Resampling.LANCZOS)
        for width, target in targets:
            frame = image
            if width != largest:
                frame = image.copy()
                frame.thumbnail((width, width * 4), Image.Resampling.LANCZOS)
            if frame.mode not in ("RGB", "L"):
                frame = frame.convert("RGB")
            temporary = target + ".tmp"
            frame.save(temporary, "JPEG", quality=82, optimize=True, progressive=True)
            os.replace(temporary, target)


def ensure_thumb(path, width):
    """Path to a cached preview, generating it on demand. None when it cannot
    be built (unreadable format, missing file)."""
    target = cache_path(path, width)
    if not target:
        return None
    if os.path.isfile(target):
        return target
    try:
        build(path, [(width, target)])
    except Exception:
        if os.path.exists(target):
            os.remove(target)
        return None
    return target


def prewarm(path):
    """Generate the grid preview during a scan; ignore anything unreadable."""
    target = cache_path(path, PREWARM_WIDTH)
    if not target or os.path.isfile(target):
        return
    try:
        build(path, [(PREWARM_WIDTH, target)])
    except Exception:
        pass
