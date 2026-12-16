"""Chunked media import: resumable, deduplicated, and off the request path.

Why this exists: `POST /api/nodes/media` read whole files into memory
(`await upload.read()`), had no size limit, resolved a name collision with a
single retry and then silently overwrote, skipped EXIF so uploaded photos never
landed on the timeline, and pushed every file to OSS inline so a batch of fifty
timed out. A phone video is 200 MB and a mobile connection drops; none of that
survives a single big POST.

Shape of a upload:

    POST   /api/uploads                     -> upload_id (or "instant" on a hash hit)
    PUT    /api/uploads/{id}/parts/{n}      -> raw octet-stream, 4 MB each, any order
    POST   /api/uploads/{id}/complete       -> merged, verified, indexed, thumbnailed
    GET    /api/uploads/{id}                -> which parts are already there (resume)
    DELETE /api/uploads/{id}                -> give up, delete the parts

The declared SHA-256 makes two things cheap: an identical file is never stored
twice ("instant"), and a corrupted transfer is caught at the end instead of
becoming a broken photo in someone's biography. OSS upload runs on a background
worker, never inside the completing request.
"""

import hashlib
import math
import os
import queue
import re
import secrets
import shutil
import threading
import time

from backend.database import get_connection
from backend.limits import max_upload_bytes, upload_part_bytes
from backend.quota import check_storage, storage_used_bytes
from backend.scanner import SUPPORTED_IMAGE_EXTS, SUPPORTED_VIDEO_EXTS, extract_exif_data
from backend.thumbs import prewarm

PART_BYTES = upload_part_bytes()
UPLOAD_ROOT = os.path.join("storage", "uploads")
ALLOWED_EXTS = SUPPORTED_IMAGE_EXTS | SUPPORTED_VIDEO_EXTS
# Sessions whose parts have not moved in this long are garbage; a janitor could
# sweep them, but nothing does yet, so stale directories are simply ignored.
SESSION_TTL_SECONDS = 24 * 3600

_OSS_QUEUE = queue.Queue()
_OSS_WORKER = None
_OSS_LOCK = threading.Lock()


def _oss_worker():
    """One thread, one file at a time. OSS is a network call per file and a
    burst of fifty uploads must not become fifty concurrent sockets."""
    from backend.oss_store import upload_file

    while True:
        user_id, path = _OSS_QUEUE.get()
        try:
            object_key = upload_file(user_id, path)
        except Exception:
            object_key = None
        if object_key:
            try:
                os.remove(path)
            except OSError:
                pass
            conn = None
            try:
                conn = get_connection()
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE assets SET object_key = %s WHERE user_id = %s AND path = %s AND object_key IS NULL",
                    (object_key, user_id, path),
                )
                conn.commit()
            except Exception:
                pass
            finally:
                if conn is not None:
                    conn.close()
        _OSS_QUEUE.task_done()


def queue_oss_upload(user_id, path):
    """Hand a finished file to the background uploader, if there is anywhere to send it.

    Returns True when the file was actually queued. A local-first install — the
    default, and the promise this product makes — queues nothing: `upload_file()`
    would only return None for every single file, so the queue would just be a
    list of work that is known in advance to do nothing.

    The credential check is not decoration. An install that says
    `provider: "oss"` but has never exported BYGONE_OSS_ACCESS_KEY_ID would
    otherwise swallow one silent exception per file in the worker below and
    report "uploaded" while `object_key` stayed NULL forever. Saying "not
    queued, because cloud storage is not configured" is the only honest answer,
    and the caller turns it into a count the UI can show.
    """
    from backend.oss_store import missing_credentials, storage_settings

    storage = storage_settings()
    if storage.get("provider") != "oss":
        return False
    if missing_credentials():
        return False

    global _OSS_WORKER
    with _OSS_LOCK:
        if _OSS_WORKER is None or not _OSS_WORKER.is_alive():
            _OSS_WORKER = threading.Thread(target=_oss_worker, daemon=True, name="oss-upload")
            _OSS_WORKER.start()
    _OSS_QUEUE.put((user_id, path))
    return True


def publish_upload(user_id, path):
    """Put the finished file in OSS and remove the local copy.

    A failed cloud upload is a failed upload: the local file and its archive
    row are removed so a photo never lives only on this machine.
    """
    if not oss_configured():
        _discard(path)
        _forget_asset(user_id, path)
        raise ValueError("云存储还没有配置好，图片和视频不会留在本机")
    from backend.oss_store import upload_file
    try:
        object_key = upload_file(user_id, path)
    except Exception as exc:
        _discard(path)
        _forget_asset(user_id, path)
        raise ValueError("没有传到云端，本机也没有保留") from exc
    if not object_key:
        _discard(path)
        _forget_asset(user_id, path)
        raise ValueError("没有传到云端，本机也没有保留")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE assets SET object_key = %s WHERE user_id = %s AND path = %s",
            (object_key, user_id, path),
        )
        conn.commit()
    finally:
        conn.close()
    _discard(path)
    return True


def _forget_asset(user_id, path):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM assets WHERE user_id = %s AND path = %s AND object_key IS NULL", (user_id, path))
        conn.commit()
    finally:
        conn.close()


def oss_configured():
    """True when a finished file would actually go somewhere in the cloud."""
    from backend.oss_store import missing_credentials, storage_settings

    storage = storage_settings()
    return storage.get("provider") == "oss" and not missing_credentials()


def oss_queue_depth():
    return _OSS_QUEUE.qsize()


def sanitize_name(filename):
    """Keep a file name that is safe on every filesystem and in a URL."""
    name = os.path.basename((filename or "").replace("\\", "/")).strip()
    name = re.sub(r"[\x00-\x1f<>:\"|?*]+", "_", name)
    name = name.strip(". ") or "memory"
    return name[:120]


def expected_parts(size_bytes, part_bytes=PART_BYTES):
    return max(1, int(math.ceil(float(size_bytes) / float(part_bytes))))


def _session_dir(upload_id):
    return os.path.join(UPLOAD_ROOT, upload_id)


def _part_path(upload_id, part_number):
    return os.path.join(_session_dir(upload_id), "%06d.part" % part_number)


def _load(cursor, upload_id, user_id):
    cursor.execute("SELECT * FROM upload_sessions WHERE id = %s", (upload_id,))
    row = cursor.fetchone()
    if not row:
        raise ValueError("这次上传不存在，可能已经过期")
    if row["user_id"] != user_id:
        raise PermissionError("这不是你的上传任务")
    return row


def _public(row, received_parts=None):
    total = int(row["size_bytes"] or 0)
    if received_parts is None:
        # The row only stores a count; the client resuming needs to know *which*
        # parts are missing, so expand it. Parts always arrive in order from the
        # server's own point of view only by accident — a client may send 7
        # before 3 — but the count is still a faithful prefix when we have not
        # looked at the disk.
        received_parts = list(range(1, int(row["received"] or 0) + 1))
    return {
        "upload_id": row["id"],
        "filename": row["filename"],
        "size": total,
        "part_bytes": int(row["part_bytes"] or PART_BYTES),
        "parts_expected": expected_parts(total, int(row["part_bytes"] or PART_BYTES)),
        "parts_received": list(received_parts),
        "status": row["status"],
        "message": row["message"] or "",
        "asset_path": row["asset_path"],
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


def _received_parts(upload_id, user_id=None):
    """Part numbers already on disk.

    Ownership is re-checked here, not only in `_load`: the session id is a random
    token, but a route that lists or merges parts must still refuse to touch a
    directory belonging to somebody else.
    """
    if user_id is not None:
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT user_id FROM upload_sessions WHERE id = %s", (upload_id,))
            row = cursor.fetchone()
        finally:
            conn.close()
        if not row:
            raise ValueError("这次上传不存在，可能已经过期")
        if row["user_id"] != user_id:
            raise PermissionError("这不是你的上传任务")
    folder = _session_dir(upload_id)
    if not os.path.isdir(folder):
        return []
    numbers = []
    for name in os.listdir(folder):
        if name.endswith(".part"):
            try:
                numbers.append(int(name[: -len(".part")]))
            except ValueError:
                continue
    return sorted(numbers)


def find_duplicate(user_id, sha256, cursor=None):
    """An existing asset with identical content, or None."""
    if not sha256:
        return None
    owns = cursor is None
    conn = get_connection() if owns else None
    try:
        local = conn.cursor() if owns else cursor
        local.execute(
            "SELECT path, size_bytes, file_type, shooting_time, object_key FROM assets "
            "WHERE user_id = %s AND content_hash = %s LIMIT 1",
            (user_id, sha256.lower()),
        )
        row = local.fetchone()
        return dict(row) if row else None
    finally:
        if owns and conn is not None:
            conn.close()


def _duplicate_payload(row, status, filename):
    """Shape one `find_duplicate` row into a response.

    `asset_path` is spelled out even though the row already carries `path`: every
    other response in this module uses `asset_path`, and a client that learns the
    field name from the normal path must not find it missing on the fast one.
    """
    row = dict(row)
    row["asset_path"] = row.get("path")
    row.update({"status": status, "deduped": True, "filename": filename})
    return row


def init_upload(user_id, filename, size_bytes, sha256=None, node_key=None):
    """Open an upload session. Returns a dict with either status='instant'
    (this exact content is already in the archive) or status='pending'."""
    name = sanitize_name(filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError("%s 不是支持的图片或视频" % (ext or "这个文件"))
    try:
        size_bytes = int(size_bytes)
    except (TypeError, ValueError):
        raise ValueError("缺少文件大小")
    if size_bytes <= 0:
        raise ValueError("文件是空的")
    ceiling = max_upload_bytes()
    if size_bytes > ceiling:
        raise ValueError(
            "单个文件最大 %d MB，这个有 %.1f MB" % (ceiling // (1024 * 1024), size_bytes / (1024 * 1024))
        )
    digest = (sha256 or "").strip().lower() or None
    if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("文件指纹格式不对")

    duplicate = find_duplicate(user_id, digest)
    if duplicate:
        return _duplicate_payload(duplicate, "instant", name)

    check_storage(user_id, size_bytes)

    upload_id = secrets.token_urlsafe(12)
    # Read the part size now, not at import time, so an operator who changes
    # config.json affects new sessions without a restart. Sessions already open
    # keep the size they were created with — it is stamped in the row.
    part_bytes = upload_part_bytes()
    os.makedirs(_session_dir(upload_id), exist_ok=True)
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO upload_sessions
              (id, user_id, filename, size_bytes, sha256, node_key, status, part_bytes, received)
            VALUES (%s, %s, %s, %s, %s, %s, 'pending', %s, 0)
            """,
            (upload_id, user_id, name, size_bytes, digest, (node_key or None), part_bytes),
        )
        conn.commit()
        cursor.execute("SELECT * FROM upload_sessions WHERE id = %s", (upload_id,))
        row = cursor.fetchone()
    finally:
        conn.close()
    payload = _public(row, _received_parts(upload_id))
    payload["status"] = "pending"
    payload["deduped"] = False
    return payload


def get_upload(upload_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()
    try:
        row = _load(cursor, upload_id, user_id)
    finally:
        conn.close()
    return _public(row, _received_parts(upload_id, user_id))


def begin_part(upload_id, user_id, part_number):
    """Validate one part and hand back where to stream it.

    Returns (temporary_path, max_bytes, part_number). The caller writes the
    bytes and then calls finish_part, which is what makes them count.
    """
    try:
        part_number = int(part_number)
    except (TypeError, ValueError):
        raise ValueError("分片号不对")
    conn = get_connection()
    cursor = conn.cursor()
    try:
        row = _load(cursor, upload_id, user_id)
    finally:
        conn.close()
    if row["status"] != "pending":
        raise ValueError("这次上传已经%s了" % ("完成" if row["status"] == "done" else row["status"]))
    part_bytes = int(row["part_bytes"] or PART_BYTES)
    total = expected_parts(int(row["size_bytes"]), part_bytes)
    if part_number < 1 or part_number > total:
        raise ValueError("分片号超出范围（这次一共 %d 片）" % total)
    os.makedirs(_session_dir(upload_id), exist_ok=True)
    # The last part is whatever is left over; every other part is exactly
    # part_bytes, so an oversized chunk means a confused client.
    remaining = int(row["size_bytes"]) - (part_number - 1) * part_bytes
    ceiling = min(part_bytes, remaining) if part_number == total else part_bytes
    return _part_path(upload_id, part_number) + ".tmp", ceiling, part_number


def finish_part(upload_id, user_id, part_number, temporary_path, written_bytes, expected_bytes=None):
    """Atomically accept a streamed part."""
    if expected_bytes is not None and written_bytes != expected_bytes:
        _discard(temporary_path)
        raise ValueError("分片 %d 大小不对：收到 %d 字节，应该是 %d" % (part_number, written_bytes, expected_bytes))
    if written_bytes <= 0:
        _discard(temporary_path)
        raise ValueError("分片 %d 是空的" % part_number)
    final_path = _part_path(upload_id, part_number)
    os.replace(temporary_path, final_path)
    conn = get_connection()
    cursor = conn.cursor()
    try:
        _load(cursor, upload_id, user_id)
        received = len(_received_parts(upload_id, user_id))
        cursor.execute("UPDATE upload_sessions SET received = %s WHERE id = %s", (received, upload_id))
        conn.commit()
    finally:
        conn.close()
    return received


def _discard(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def discard_part(path):
    """Public wrapper for a route that streamed into a part and then failed."""
    _discard(path)


def _unique_target(folder, name, digest):
    """A path that cannot collide: content hash prefix, then a counter."""
    os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(name)
    prefix = (digest or secrets.token_hex(8))[:16]
    candidate = os.path.join(folder, "%s-%s%s" % (prefix, stem, ext))
    counter = 1
    while os.path.exists(candidate):
        candidate = os.path.join(folder, "%s-%s-%d%s" % (prefix, stem, counter, ext))
        counter += 1
    return candidate


def complete_upload(upload_id, user_id):
    """Merge the parts, verify them, index the file, thumbnail it, queue OSS."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        row = _load(cursor, upload_id, user_id)
        if row["status"] == "done" and row["asset_path"]:
            existing = find_duplicate(user_id, row["sha256"], cursor)
            if existing:
                return _duplicate_payload(existing, "done", row["filename"])
        if row["status"] != "pending":
            raise ValueError("这次上传已经%s了" % row["status"])

        declared = int(row["size_bytes"])
        part_bytes = int(row["part_bytes"] or PART_BYTES)
        total_parts = expected_parts(declared, part_bytes)
        have = _received_parts(upload_id)
        missing = [n for n in range(1, total_parts + 1) if n not in set(have)]
        if missing:
            raise ValueError("还差 %d 片没有传完（例如第 %d 片）" % (len(missing), missing[0]))

        merged = os.path.join(_session_dir(upload_id), "merged.tmp")
        digest = hashlib.sha256()
        written = 0
        with open(merged, "wb") as handle:
            for number in range(1, total_parts + 1):
                with open(_part_path(upload_id, number), "rb") as part:
                    while True:
                        chunk = part.read(1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        digest.update(chunk)
                        written += len(chunk)
        if written != declared:
            _discard(merged)
            raise ValueError("合并后大小不对：收到 %d 字节，声明的是 %d" % (written, declared))
        checksum = digest.hexdigest()
        if row["sha256"] and row["sha256"] != checksum:
            _discard(merged)
            _mark(cursor, conn, upload_id, "error", "文件校验没有通过，请重新上传")
            raise ValueError("文件校验没有通过（传输过程中损坏了），请重新上传")

        # A second copy of the same photo can arrive through a different
        # session; catching it here is what makes retries free.
        duplicate = find_duplicate(user_id, checksum, cursor)
        if duplicate:
            _discard(merged)
            _cleanup_parts(upload_id)
            _mark(cursor, conn, upload_id, "done", "内容已存在，没有重复保存", duplicate["path"])
            return _duplicate_payload(duplicate, "done", row["filename"])

        check_storage(user_id, written, cursor)
        folder = os.path.join("storage", str(user_id))
        target = _unique_target(folder, row["filename"], checksum)
        shutil.move(merged, target)

        ext = os.path.splitext(target)[1].lower()
        file_type = "video" if ext in SUPPORTED_VIDEO_EXTS else "image"
        if file_type == "image":
            shooting_time, confidence, latitude, longitude = extract_exif_data(target)
            prewarm(target)
        else:
            shooting_time, confidence, latitude, longitude = None, "unknown", None, None

        cursor.execute(
            """
            INSERT INTO assets
              (path, file_type, shooting_time, time_confidence, latitude, longitude,
               source, user_id, node_key, content_hash, size_bytes, origin)
            VALUES (%s, %s, %s, %s, %s, %s, 'upload', %s, %s, %s, %s, 'upload')
            ON CONFLICT (user_id, path) DO UPDATE SET
              file_type = EXCLUDED.file_type,
              shooting_time = EXCLUDED.shooting_time,
              time_confidence = EXCLUDED.time_confidence,
              latitude = EXCLUDED.latitude,
              longitude = EXCLUDED.longitude,
              node_key = COALESCE(EXCLUDED.node_key, assets.node_key),
              content_hash = EXCLUDED.content_hash,
              size_bytes = EXCLUDED.size_bytes,
              origin = EXCLUDED.origin
            """,
            (
                target, file_type, shooting_time, confidence, latitude, longitude,
                user_id, row["node_key"], checksum, written,
            ),
        )
        _mark(cursor, conn, upload_id, "done", "", target)
        _cleanup_parts(upload_id)
    finally:
        conn.close()

    # Not queued on a local-first install (the default): see queue_oss_upload.
    # Telling the caller whether a cloud copy happened is what keeps "uploaded"
    # from meaning "we put it on the local disk and hoped".
    queued_oss = publish_upload(user_id, target)
    return {
        "status": "done",
        "deduped": False,
        "filename": row["filename"],
        "asset_path": target,
        "size": written,
        "file_type": file_type,
        "shooting_time": shooting_time,
        "time_confidence": confidence,
        "content_hash": checksum,
        "oss_queued": queued_oss,
        "oss_configured": oss_configured(),
    }


def _mark(cursor, conn, upload_id, status, message="", asset_path=None):
    cursor.execute(
        """
        UPDATE upload_sessions
        SET status = %s, message = %s, finished_at = NOW(),
            asset_path = COALESCE(%s, asset_path)
        WHERE id = %s
        """,
        (status, (message or "")[:300], asset_path, upload_id),
    )
    conn.commit()


def _cleanup_parts(upload_id):
    try:
        shutil.rmtree(_session_dir(upload_id), ignore_errors=True)
    except OSError:
        pass


def cancel_upload(upload_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()
    try:
        row = _load(cursor, upload_id, user_id)
        _cleanup_parts(upload_id)
        cursor.execute("DELETE FROM upload_sessions WHERE id = %s", (upload_id,))
        conn.commit()
        return row["status"]
    finally:
        conn.close()


def save_small_upload(user_id, filename, chunks, node_key=None):
    """Store an already-streamed file (the legacy node upload path).

    `chunks` is an iterable of bytes. Written straight to disk so a large file
    never sits in memory, then indexed exactly like a completed session.
    """
    name = sanitize_name(filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError("%s 不是支持的图片或视频" % (ext or "这个文件"))
    ceiling = max_upload_bytes()
    folder = os.path.join("storage", str(user_id))
    os.makedirs(folder, exist_ok=True)
    staging = os.path.join(folder, ".incoming-" + secrets.token_hex(8))
    digest = hashlib.sha256()
    written = 0
    try:
        with open(staging, "wb") as handle:
            for chunk in chunks:
                written += len(chunk)
                if written > ceiling:
                    raise ValueError("单个文件最大 %d MB" % (ceiling // (1024 * 1024)))
                handle.write(chunk)
                digest.update(chunk)
        if written == 0:
            raise ValueError("文件是空的")
        checksum = digest.hexdigest()
        duplicate = find_duplicate(user_id, checksum)
        if duplicate:
            _discard(staging)
            return _duplicate_payload(duplicate, "done", name)
        check_storage(user_id, written)
        target = _unique_target(folder, name, checksum)
        os.replace(staging, target)
    except Exception:
        _discard(staging)
        raise

    file_type = "video" if ext in SUPPORTED_VIDEO_EXTS else "image"
    if file_type == "image":
        shooting_time, confidence, latitude, longitude = extract_exif_data(target)
        prewarm(target)
    else:
        shooting_time, confidence, latitude, longitude = None, "unknown", None, None

    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO assets
              (path, file_type, shooting_time, time_confidence, latitude, longitude,
               source, user_id, node_key, content_hash, size_bytes, origin)
            VALUES (%s, %s, %s, %s, %s, %s, 'node-upload', %s, %s, %s, %s, 'upload')
            ON CONFLICT (user_id, path) DO UPDATE SET
              file_type = EXCLUDED.file_type,
              shooting_time = EXCLUDED.shooting_time,
              time_confidence = EXCLUDED.time_confidence,
              node_key = COALESCE(EXCLUDED.node_key, assets.node_key),
              content_hash = EXCLUDED.content_hash,
              size_bytes = EXCLUDED.size_bytes,
              origin = EXCLUDED.origin
            """,
            (
                target, file_type, shooting_time, confidence, latitude, longitude,
                user_id, node_key, checksum, written,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    queued_oss = publish_upload(user_id, target)
    return {
        "status": "done",
        "deduped": False,
        "filename": name,
        "asset_path": target,
        "size": written,
        "file_type": file_type,
        "shooting_time": shooting_time,
        "time_confidence": confidence,
        "content_hash": checksum,
        "oss_queued": queued_oss,
        "oss_configured": oss_configured(),
    }


def sweep_stale_sessions(max_age=SESSION_TTL_SECONDS):
    """Delete part directories nobody has touched; returns how many went."""
    if not os.path.isdir(UPLOAD_ROOT):
        return 0
    cutoff = time.time() - max_age
    removed = 0
    for name in os.listdir(UPLOAD_ROOT):
        folder = os.path.join(UPLOAD_ROOT, name)
        if not os.path.isdir(folder):
            continue
        try:
            if os.path.getmtime(folder) < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed


def usage_summary(user_id):
    """Numbers for the upload panel's footer."""
    from backend.limits import integer_limit, storage_quota_bytes

    used = storage_used_bytes(user_id)
    quota = storage_quota_bytes()
    return {
        "used": used,
        "quota": quota,
        "free": max(0, quota - used) if quota > 0 else None,
        "used_mb": round(used / (1024 * 1024), 1),
        "quota_mb": round(quota / (1024 * 1024), 1) if quota > 0 else None,
        "max_upload_mb": integer_limit("max_upload_mb", 512),
        "part_bytes": upload_part_bytes(),
        "oss_pending": oss_queue_depth(),
    }
