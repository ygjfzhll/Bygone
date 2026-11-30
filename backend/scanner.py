import os
import datetime
from PIL import Image, ExifTags
from backend.database import get_connection

SUPPORTED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.heic', '.tif', '.tiff'}
SUPPORTED_VIDEO_EXTS = {'.mp4', '.mov', '.m4v', '.avi', '.mkv'}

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

def extract_exif_data(file_path):
    shooting_time = None
    time_confidence = 'unknown'
    latitude = None
    longitude = None

    try:
        with Image.open(file_path) as img:
            exif = img.getexif()
            if exif:
                # Find DateTimeOriginal (36867) or DateTime (306)
                for tag_id, value in exif.items():
                    tag = ExifTags.TAGS.get(tag_id, tag_id)
                    if tag == 'DateTimeOriginal' and value:
                        shooting_time = str(value).strip()
                        time_confidence = 'exif'
                        break
                if not shooting_time:
                    for tag_id, value in exif.items():
                        tag = ExifTags.TAGS.get(tag_id, tag_id)
                        if tag == 'DateTime' and value:
                            shooting_time = str(value).strip()
                            time_confidence = 'exif'
                            break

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

def scan_directory(folder_path: str, user_id: int):
    if not os.path.exists(folder_path) or not os.path.isdir(folder_path):
        raise ValueError(f"Invalid directory path: {folder_path}")

    conn = get_connection()
    cursor = conn.cursor()
    
    count = 0
    errors = 0

    for root, _, files in os.walk(folder_path):
        for file in files:
            ext = os.path.splitext(file)[1].lower()
            if ext not in SUPPORTED_IMAGE_EXTS and ext not in SUPPORTED_VIDEO_EXTS:
                continue

            file_path = os.path.join(root, file)
            file_type = 'image' if ext in SUPPORTED_IMAGE_EXTS else 'video'

            shooting_time, time_confidence, latitude, longitude = extract_exif_data(file_path)

            try:
                cursor.execute("""
                    INSERT INTO assets (path, file_type, shooting_time, time_confidence, latitude, longitude, source, user_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (path) DO UPDATE SET
                        file_type = EXCLUDED.file_type,
                        shooting_time = EXCLUDED.shooting_time,
                        time_confidence = EXCLUDED.time_confidence,
                        latitude = EXCLUDED.latitude,
                        longitude = EXCLUDED.longitude,
                        source = EXCLUDED.source,
                        user_id = EXCLUDED.user_id
                    WHERE assets.user_id IS NULL OR assets.user_id = EXCLUDED.user_id
                """, (file_path, file_type, shooting_time, time_confidence, latitude, longitude, folder_path, user_id))
                count += 1
            except Exception as e:
                errors += 1

    conn.commit()
    conn.close()
    return {"scanned": count, "errors": errors}
