import os
import datetime
from PIL import Image, ExifTags
from backend.database import get_connection
from backend.archive import place_assets_on_story
from backend.thumbs import prewarm

SUPPORTED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.heic', '.tif', '.tiff'}
SUPPORTED_VIDEO_EXTS = {'.mp4', '.mov', '.m4v', '.avi', '.mkv'}

# Commit every so often so a long scan shows up in other sessions while it runs.
COMMIT_EVERY = 100

def convert_to_degrees(value, ref):
    try:
        d = float(value[0])
        m = float(value[1])
        s = float(value[2])
        deg = d + (m / 60.0) + (s / 3600.0)
        if ref in ['S', 'W']:
            deg = -deg
        return deg
    except Exception:
        return None


# Real cameras put DateTimeOriginal in the Exif sub-IFD, not in IFD0, so
# `getexif().items()` alone never sees it and every photo fell back to the file
# mtime marked 'inferred'. 0x8769 is the pointer to that sub-IFD.
EXIF_SUB_IFD = 0x8769


def _tagged_items(exif):
    """IFD0 tags followed by the Exif sub-IFD's, as (tag_name, value) pairs."""
    pairs = [(ExifTags.TAGS.get(tag_id, tag_id), value) for tag_id, value in exif.items()]
    get_ifd = getattr(exif, "get_ifd", None)
    if callable(get_ifd):
        try:
            sub = get_ifd(EXIF_SUB_IFD) or {}
        except Exception:
            sub = {}
        pairs.extend((ExifTags.TAGS.get(tag_id, tag_id), value) for tag_id, value in sub.items())
    return pairs


def _first_tag(pairs, wanted):
    for name, value in pairs:
        if name == wanted and value:
            return str(value).strip()
    return None

def extract_exif_data(file_path):
    shooting_time = None
    time_confidence = 'unknown'
    latitude = None
    longitude = None

    try:
        with Image.open(file_path) as img:
            exif = img.getexif()
            if exif:
                pairs = _tagged_items(exif)
                # DateTimeOriginal wins over DateTime: it is when the shutter
                # fired, not when the file was last rewritten by an editor.
                shooting_time = _first_tag(pairs, 'DateTimeOriginal') or _first_tag(pairs, 'DateTime')
                if shooting_time:
                    time_confidence = 'exif'

                # GPSInfo
                gps_info = None
                for tag_id, value in exif.items():
                    tag = ExifTags.TAGS.get(tag_id, tag_id)
                    if tag == 'GPSInfo':
                        gps_info = value
                        break

                if gps_info:
                    # Parse GPS dict or IFD
                    # Pillow exif.get_ifd(ExifTags.Base.GPSInfo) or direct dict
                    try:
                        gps_data = {}
                        if hasattr(exif, 'get_ifd'):
                            gps_ifd = exif.get_ifd(0x8825) # GPSInfo IFD tag
                            if gps_ifd:
                                for k, v in gps_ifd.items():
                                    sub_tag = ExifTags.GPSTAGS.get(k, k)
                                    gps_data[sub_tag] = v
                        elif isinstance(gps_info, dict):
                            for k, v in gps_info.items():
                                sub_tag = ExifTags.GPSTAGS.get(k, k)
                                gps_data[sub_tag] = v

                        lat = gps_data.get('GPSLatitude')
                        lat_ref = gps_data.get('GPSLatitudeRef')
                        lon = gps_data.get('GPSLongitude')
                        lon_ref = gps_data.get('GPSLongitudeRef')

                        if lat and lat_ref and lon and lon_ref:
                            latitude = convert_to_degrees(lat, lat_ref)
                            longitude = convert_to_degrees(lon, lon_ref)
                    except Exception:
                        pass
    except Exception:
        # Corrupted or non-image file
        pass

    # If no EXIF time, try file modification time as inferred
    if not shooting_time:
        try:
            mtime = os.path.getmtime(file_path)
            dt = datetime.datetime.fromtimestamp(mtime)
            shooting_time = dt.strftime('%Y:%m:%d %H:%M:%S')
            time_confidence = 'inferred'
        except Exception:
            shooting_time = None
            time_confidence = 'unknown'

    return shooting_time, time_confidence, latitude, longitude


def iter_media_files(folder_path):
    """Every supported media file under the folder, in a stable order."""
    for root, dirs, files in os.walk(folder_path):
        dirs.sort()
        for file in sorted(files):
            ext = os.path.splitext(file)[1].lower()
            if ext in SUPPORTED_IMAGE_EXTS or ext in SUPPORTED_VIDEO_EXTS:
                yield os.path.join(root, file), ext


def scan_directory(folder_path, user_id, progress=None, cancel=None):
    """Index one folder.

    progress(done, total, scanned, errors) is called as the walk advances, and
    cancel (a threading.Event) stops the walk between files. The call runs in a
    worker thread, so it opens its own database connection.
    """
    if not os.path.exists(folder_path) or not os.path.isdir(folder_path):
        raise ValueError(f"Invalid directory path: {folder_path}")

    entries = list(iter_media_files(folder_path))
    total = len(entries)
    if progress:
        progress(0, total, 0, 0)

    conn = get_connection()
    cursor = conn.cursor()

    count = 0
    errors = 0
    cancelled = False

    try:
        for done, (file_path, ext) in enumerate(entries, start=1):
            if cancel is not None and cancel.is_set():
                cancelled = True
                break

            file_type = 'image' if ext in SUPPORTED_IMAGE_EXTS else 'video'
            shooting_time, time_confidence, latitude, longitude = extract_exif_data(file_path)

            try:
                cursor.execute("""
                    INSERT INTO assets (path, file_type, shooting_time, time_confidence, latitude, longitude, source, user_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (user_id, path) DO UPDATE SET
                        file_type = EXCLUDED.file_type,
                        shooting_time = EXCLUDED.shooting_time,
                        time_confidence = EXCLUDED.time_confidence,
                        latitude = EXCLUDED.latitude,
                        longitude = EXCLUDED.longitude,
                        source = EXCLUDED.source
                """, (file_path, file_type, shooting_time, time_confidence, latitude, longitude, folder_path, user_id))
                count += 1
                # Build the grid preview now so the first visit is instant.
                if file_type == 'image':
                    prewarm(file_path)
            except Exception:
                errors += 1

            if done % COMMIT_EVERY == 0:
                conn.commit()
            if progress:
                progress(done, total, count, errors)

        conn.commit()
    finally:
        conn.close()

    if not cancelled:
        place_assets_on_story(user_id)

    return {"scanned": count, "errors": errors, "cancelled": cancelled}
