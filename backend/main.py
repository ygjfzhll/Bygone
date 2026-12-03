import io
import json
import os
import threading
import time
import zipfile
import hashlib
from PIL import Image, ImageOps
from fastapi import FastAPI, File, Form, HTTPException, Body, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from typing import Any, List, Optional
from backend.database import init_db, get_connection
from backend.scanner import scan_directory, SUPPORTED_IMAGE_EXTS, SUPPORTED_VIDEO_EXTS
from backend.thumbs import ensure_thumb, nearest_width
from backend.ai import PROVIDERS, ai_ready, ai_settings, draft_event, merge_ai_config, parse_temperature, probe_connection
from backend.scan_jobs import scan_jobs
from backend.oss_store import open_stored_file, upload_file, plaintext_secrets_in_config
from backend.shares import create_share, delete_share, list_shares, read_share
from backend.friends import accept_friend, list_friendships, request_friend
from backend.vectors import index_memory, search_memories
from backend.archive import (
    delete_asset, delete_milestone, delete_person, export_backup, import_backup,
    place_assets_on_story,
    list_stars, save_star, search_archive, set_asset_milestone, unlink_asset_person,
    update_event, update_milestone, update_person,
)
from backend.config_store import add_config, delete_config, get_config, load_config, set_config
from backend.accounts import bind_request_user, clear_session_cookie, ensure_admin, login_user, logout_user, create_user, delete_user, list_users, register_user, require_admin, require_permission, require_user_id, reset_user_password, set_session_cookie, set_user_role, OPEN_PATHS, COOKIE

app = FastAPI(title="Bygone (昔我) - Life Trajectory & Personal Memory Retrieval")

class ScanRequest(BaseModel):
    folder_path: str

class DraftRequest(BaseModel):
    text: str

class ProfileRequest(BaseModel):
    name: str
    birth_date: str
    birth_place: str
    birth_lat: Optional[float] = None
    birth_lon: Optional[float] = None
    death_date: Optional[str] = None

class MilestoneRequest(BaseModel):
    title: str
    category: str # 'birth', 'kindergarten', 'school', 'university', 'work', 'family'
    start_date: str
    end_date: Optional[str] = None
    description: Optional[str] = None

class PersonRequest(BaseModel):
    name: str
    relation_type: str # '发小', '同学', '朋友', '同事', '家人'
    notes: Optional[str] = None

class AssetPersonRequest(BaseModel):
    asset_path: str
    person_id: int


ALLOWED_EVENT_CATEGORIES = {
    'birth', 'growth', 'kindergarten', 'school', 'university', 'study',
    'friendship', 'work', 'marriage', 'child', 'family', 'parting', 'death', 'other',
}
ALLOWED_EMOTIONS = {'joy', 'anger', 'sorrow', 'delight', 'mixed', 'calm', 'unspecified'}

class LifeEventRequest(BaseModel):
    title: str
    category: str
    event_date: str
    end_date: Optional[str] = None
    summary: Optional[str] = None
    emotion: Optional[str] = None
    insight: Optional[str] = None
    place_name: Optional[str] = None
    person_ids: List[int] = []

def duplicate_event(user_id, title, event_date, exclude_id=None):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id FROM life_events
        WHERE user_id = %s AND title = %s AND event_date = %s
          AND (%s::int IS NULL OR id <> %s::int)
        LIMIT 1
        """,
        (user_id, title, event_date, exclude_id, exclude_id),
    )
    found = cursor.fetchone()
    conn.close()
    return found is not None

def blank_to_none(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None


class ConfigWrite(BaseModel):
    key: str
    value: Any


@app.middleware("http")
async def account_middleware(request: Request, call_next):
    user = bind_request_user(request)
    if request.url.path.startswith("/api") and request.url.path not in OPEN_PATHS and not request.url.path.startswith("/api/shared/"):
        if not user:
            return JSONResponse({"detail": "请先登录"}, status_code=401)
    return await call_next(request)

class AccountRequest(BaseModel):
    username: str
    password: str

SECRET_KEYS = {"database_dsn", "oss_access_key_secret", "password", "password_hash"}

def public_config():
    data = load_config()
    hidden = {}
    for key, value in data.items():
        if key in SECRET_KEYS:
            hidden[key] = ""
        elif key == "storage" and isinstance(value, dict):
            storage = dict(value)
            if storage.get("oss_access_key_secret"):
                storage["oss_access_key_secret"] = ""
            hidden[key] = storage
        elif key == "ai" and isinstance(value, dict):
            ai_config = dict(value)
            if ai_config.get("api_key"):
                ai_config["api_key"] = ""
            hidden[key] = ai_config
        else:
            hidden[key] = value
    return hidden

@app.post("/api/register")
def api_register(req: AccountRequest):
    try:
        user, token = register_user(req.username, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    response = JSONResponse(user)
    set_session_cookie(response, token)
    return response

@app.post("/api/login")
def api_login(req: AccountRequest):
    try:
        user, token = login_user(req.username, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    response = JSONResponse(user)
    set_session_cookie(response, token)
    return response

@app.post("/api/logout")
def api_logout(request: Request):
    logout_user(request.cookies.get(COOKIE))
    response = JSONResponse({"status": "success"})
    clear_session_cookie(response)
    return response

@app.get("/api/me")
def api_me(request: Request):
    return bind_request_user(request)

@app.get("/api/config")
def api_get_config():
    require_permission("config.manage")
    return public_config()

@app.post("/api/config")
def api_add_config(req: ConfigWrite):
    require_permission("config.manage")
    try:
        return add_config(req.key, req.value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.put("/api/config")
def api_set_config(req: ConfigWrite):
    require_permission("config.manage")
    try:
        return set_config(req.key, req.value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.delete("/api/config/{key}")
def api_delete_config(key: str):
    require_permission("config.manage")
    try:
        return delete_config(key)
    except KeyError:
        raise HTTPException(status_code=404, detail="Config key not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class NewUserRequest(BaseModel):
    username: str
    password: str

class PasswordResetRequest(BaseModel):
    password: str

@app.get("/api/users")
def api_list_users():
    return list_users()

@app.post("/api/users")
def api_create_user(req: NewUserRequest):
    try:
        return create_user(req.username, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.put("/api/users/{user_id}/password")
def api_reset_user_password(user_id: int, req: PasswordResetRequest):
    try:
        if not reset_user_password(user_id, req.password):
            raise HTTPException(status_code=404, detail="用户不存在")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "success"}

@app.delete("/api/users/{user_id}")
def api_delete_user(user_id: int):
    try:
        if not delete_user(user_id):
            raise HTTPException(status_code=404, detail="用户不存在")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "success"}


class RoleRequest(BaseModel):
    role: str

@app.put("/api/users/{user_id}/role")
def api_set_user_role(user_id: int, req: RoleRequest):
    try:
        if not set_user_role(user_id, req.role):
            raise HTTPException(status_code=404, detail="用户不存在")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "success"}



class FriendRequest(BaseModel):
    username: str

@app.get("/api/friends")
def api_list_friends():
    return list_friendships()

@app.post("/api/friends")
def api_request_friend(req: FriendRequest):
    try:
        return request_friend(req.username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.post("/api/friends/{friendship_id}/accept")
def api_accept_friend(friendship_id: int):
    try:
        return accept_friend(friendship_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

class ShareRequest(BaseModel):
    visibility: str
    username: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None

@app.get("/api/shares")
def api_list_shares():
    return list_shares()

@app.post("/api/shares")
def api_create_share(req: ShareRequest):
    try:
        return create_share(req.visibility, req.username, req.start_date, req.end_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.delete("/api/shares/{share_id}")
def api_delete_share(share_id: int):
    if not delete_share(share_id):
        raise HTTPException(status_code=404, detail="分享不存在")
    return {"status": "success"}

@app.get("/api/shared/{token}")
def api_read_share(token: str):
    try:
        return read_share(token)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except LookupError:
        raise HTTPException(status_code=404, detail="分享不存在或已取消")

@app.on_event("startup")
def startup_event():
    init_db()
    ensure_admin()
    for key in plaintext_secrets_in_config():
        print("[bygone] warning: config/config.json still contains " + key + "; it is ignored, delete it and use the BYGONE_OSS_* environment variables")


@app.post("/api/upload-oss")
def api_upload_oss():
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT path, object_key FROM assets WHERE user_id = %s", (user_id,))
    rows = cursor.fetchall()
    uploaded = 0
    skipped = 0
    errors = []
    for row in rows:
        if row.get("object_key"):
            skipped += 1
            continue
        try:
            object_key = upload_file(user_id, row["path"])
            cursor.execute(
                "UPDATE assets SET object_key = %s WHERE path = %s AND user_id = %s",
                (object_key, row["path"], user_id),
            )
            conn.commit()
            uploaded += 1
        except Exception as exc:
            conn.rollback()
            errors.append(str(exc))
    conn.close()
    return {"uploaded": uploaded, "skipped": skipped, "errors": errors[:8]}


@app.post("/api/nodes/media")
async def api_node_media(node_key: str = Form(...), files: List[UploadFile] = File(...)):
    user_id = require_user_id()
    saved = 0
    errors = []
    allowed = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".mp4", ".mov", ".m4v", ".avi", ".mkv"}
    conn = get_connection()
    cursor = conn.cursor()
    for upload in files:
        name = os.path.basename(upload.filename or "memory")
        ext = os.path.splitext(name)[1].lower()
        if ext not in allowed:
            errors.append(name + " 不是支持的图片或视频")
            continue
        folder = os.path.join("storage", str(user_id))
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(folder, name)
        if os.path.exists(target):
            target = os.path.join(folder, str(user_id) + "-" + name)
        content = await upload.read()
        with open(target, "wb") as handle:
            handle.write(content)
        file_type = "video" if ext in {".mp4", ".mov", ".m4v", ".avi", ".mkv"} else "image"
        object_key = None
        try:
            object_key = upload_file(user_id, target)
        except ValueError:
            object_key = None
        except Exception as exc:
            errors.append(str(exc))
        cursor.execute(
            """
            INSERT INTO assets (path, file_type, shooting_time, time_confidence, source, user_id, object_key, node_key)
            VALUES (%s, %s, %s, 'unknown', 'node-upload', %s, %s, %s)
            ON CONFLICT (user_id, path) DO UPDATE SET node_key = EXCLUDED.node_key, object_key = COALESCE(EXCLUDED.object_key, assets.object_key)
            """,
            (os.path.abspath(target), file_type, None, user_id, object_key, node_key),
        )
        saved += 1
    conn.commit()
    conn.close()
    return {"saved": saved, "errors": errors[:6]}


@app.get("/api/nodes/{node_key}/media")
def api_node_media_list(node_key: str):
    user_id = require_user_id()
    place_assets_on_story(user_id)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT path, file_type, shooting_time, time_confidence, object_key
        FROM assets
        WHERE user_id = %s AND node_key = %s
        ORDER BY shooting_time DESC NULLS LAST
        """,
        (user_id, node_key),
    )
    rows = []
    for row in cursor.fetchall():
        item = dict(row)
        when = item.get("shooting_time")
        if item.get("time_confidence") == "unknown":
            when = None
        item["when"] = when
        item.pop("shooting_time", None)
        rows.append(item)
    conn.close()
    return rows

@app.get("/api/media/file")
def api_media_file(path: str):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT path, file_type, object_key FROM assets WHERE user_id = %s AND path = %s", (user_id, path))
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="文件不存在")
    if os.path.isfile(row["path"]):
        return FileResponse(row["path"])
    if row.get("object_key"):
        try:
            remote = open_stored_file(row["object_key"])
        except Exception:
            raise HTTPException(status_code=404, detail="云端文件打不开")
        return StreamingResponse(remote, media_type="application/octet-stream")
    raise HTTPException(status_code=404, detail="文件不存在")

@app.get("/api/media/thumb")
def api_media_thumb(path: str, w: int = 480):
    """Small cached JPEG preview. Full-size originals are too heavy for a grid."""
    row = _owned_asset(require_user_id(), path)
    if not row:
        raise HTTPException(status_code=404, detail="文件不存在")
    if row["file_type"] != "image":
        raise HTTPException(status_code=415, detail="不是图片，无法生成缩略图")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="原文件不在本机")

    target = ensure_thumb(path, nearest_width(w))
    if not target:
        raise HTTPException(status_code=415, detail="这个格式无法生成缩略图")
    return FileResponse(target, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})

MEDIA_EXTS = SUPPORTED_IMAGE_EXTS | SUPPORTED_VIDEO_EXTS

# Every API call opens its own database connection, which costs more than
# serving a small JPEG. A grid asks for dozens of previews at once, so the
# ownership check is memoised for a few minutes.
_THUMB_OWNERS = {}
_THUMB_OWNER_TTL = 300
_THUMB_DB = threading.local()


def _thumb_connection():
    """One connection per worker thread: opening a connection per preview is
    more expensive than the preview itself."""
    conn = getattr(_THUMB_DB, "conn", None)
    if conn is None or conn.closed:
        conn = get_connection()
        _THUMB_DB.conn = conn
    return conn


def _owned_asset(user_id, path):
    key = (user_id, path)
    now = time.monotonic()
    cached = _THUMB_OWNERS.get(key)
    if cached and now - cached[0] < _THUMB_OWNER_TTL:
        return cached[1]
    cursor = _thumb_connection().cursor()
    cursor.execute("SELECT path, file_type FROM assets WHERE user_id = %s AND path = %s", (user_id, path))
    row = cursor.fetchone()
    if row:
        if len(_THUMB_OWNERS) > 5000:
            _THUMB_OWNERS.clear()
        _THUMB_OWNERS[key] = (now, row)
        return row
    return None


def _media_count(folder):
    try:
        with os.scandir(folder) as entry:
            return sum(1 for item in entry if os.path.splitext(item.name)[1].lower() in MEDIA_EXTS)
    except OSError:
        return 0


@app.get("/api/fs/list")
def api_fs_list(path: str = ""):
    """Click-through folder browser, so nobody has to type an absolute path."""
    require_user_id()
    target = (path or "").strip() or os.path.expanduser("~")
    if not os.path.isdir(target):
        raise HTTPException(status_code=404, detail="目录不存在")
    target = os.path.abspath(target)

    dirs = []
    try:
        with os.scandir(target) as entry:
            for item in entry:
                if item.name.startswith('.') or not item.is_dir():
                    continue
                dirs.append({"name": item.name, "path": item.path, "media": _media_count(item.path)})
    except OSError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    dirs.sort(key=lambda item: (-item["media"], item["name"].lower()))

    parent = os.path.dirname(target.rstrip(os.sep)) or target
    home = os.path.expanduser("~")
    shortcuts = []
    for label, candidate in (
        ("主目录", home),
        ("图片", os.path.join(home, "Pictures")),
        ("桌面", os.path.join(home, "Desktop")),
        ("C 盘用户", "/mnt/c/Users" if os.path.isdir("/mnt/c/Users") else ""),
    ):
        if candidate and os.path.isdir(candidate):
            shortcuts.append({"label": label, "path": candidate})

    return {
        "path": target,
        "parent": parent,
        "dirs": dirs[:200],
        "media_here": sum(1 for name in os.listdir(target) if os.path.splitext(name)[1].lower() in MEDIA_EXTS),
        "shortcuts": shortcuts,
    }


@app.get("/api/milestones/suggest")
def api_milestone_suggest():
    """Contiguous runs of years that contain photos, one suggestion each."""
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT shooting_time FROM assets WHERE user_id = %s AND shooting_time IS NOT NULL", (user_id,))
    years = {}
    for row in cursor.fetchall():
        text = str(row["shooting_time"])
        digits = text[:4]
        if digits.isdigit():
            years[int(digits)] = years.get(int(digits), 0) + 1
    conn.close()

    if not years:
        return []

    ordered = sorted(years)
    runs = []
    start = previous = ordered[0]
    for year in ordered[1:]:
        if year - previous <= 1:
            previous = year
            continue
        runs.append((start, previous))
        start = previous = year
    runs.append((start, previous))

    suggestions = []
    for first, last in runs:
        total = sum(years.get(year, 0) for year in range(first, last + 1))
        title = str(first) if first == last else "%d–%d" % (first, last)
        suggestions.append({
            "title": title,
            "category": "other",
            "start_date": "%d-01-01" % first,
            "end_date": "%d-12-31" % last,
            "description": "%d 张照片" % total,
        })
    return suggestions


@app.post("/api/scan")
def api_scan(req: ScanRequest):
    job = scan_jobs.start(req.folder_path, require_user_id())
    return {"status": "started", "job_id": job.id}

@app.get("/api/scan/{job_id}")
def api_scan_status(job_id: str):
    job = scan_jobs.get(job_id, require_user_id())
    if not job:
        raise HTTPException(status_code=404, detail="没有这个扫描任务")
    return job.snapshot()

@app.post("/api/scan/{job_id}/cancel")
def api_scan_cancel(job_id: str):
    job = scan_jobs.cancel(job_id, require_user_id())
    if not job:
        raise HTTPException(status_code=404, detail="没有这个扫描任务")
    return job.snapshot()

@app.get("/api/assets")
def api_get_assets():
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT a.*, m.title as milestone_title
        FROM assets a
        LEFT JOIN milestones m ON a.milestone_id = m.id AND m.user_id = a.user_id
        WHERE a.user_id = %s
        ORDER BY a.shooting_time DESC
    """, (user_id,))
    rows = cursor.fetchall()
    
    # Also fetch associated persons for each asset
    assets = []
    for row in rows:
        d = dict(row)
        cursor.execute("""
            SELECT p.* FROM persons p
            JOIN asset_persons ap ON p.id = ap.person_id
            WHERE ap.asset_path = %s AND p.user_id = %s
        """, (d['path'], user_id))
        d['persons'] = [dict(pr) for pr in cursor.fetchall()]
        assets.append(d)

    conn.close()
    return assets

@app.get("/api/profile")
def api_get_profile():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_profile WHERE user_id = %s LIMIT 1", (require_user_id(),))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

@app.post("/api/profile")
def api_save_profile(req: ProfileRequest):
    conn = get_connection()
    cursor = conn.cursor()
    user_id = require_user_id()
    cursor.execute("DELETE FROM user_profile WHERE user_id = %s", (user_id,))
    cursor.execute("""
        INSERT INTO user_profile (name, birth_date, birth_place, birth_lat, birth_lon, death_date, user_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (
        req.name.strip(),
        req.birth_date,
        req.birth_place.strip(),
        req.birth_lat,
        req.birth_lon,
        blank_to_none(req.death_date),
        user_id,
    ))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.get("/api/milestones")
def api_get_milestones():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM milestones WHERE user_id = %s ORDER BY start_date ASC", (require_user_id(),))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/milestones")
def api_create_milestone(req: MilestoneRequest):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO milestones (title, category, start_date, end_date, description, user_id)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (req.title, req.category, req.start_date, req.end_date, req.description, require_user_id()))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.get("/api/persons")
def api_get_persons():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM persons WHERE user_id = %s", (require_user_id(),))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/persons")
def api_create_person(req: PersonRequest):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO persons (name, relation_type, notes, user_id)
        VALUES (%s, %s, %s, %s)
    """, (req.name, req.relation_type, req.notes, require_user_id()))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.post("/api/asset-person")
def api_link_asset_person(req: AssetPersonRequest):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT path FROM assets WHERE path = %s AND user_id = %s", (req.asset_path, user_id))
        owned_asset = cursor.fetchone()
        cursor.execute("SELECT id FROM persons WHERE id = %s AND user_id = %s", (req.person_id, user_id))
        owned_person = cursor.fetchone()
        if not owned_asset or not owned_person:
            raise HTTPException(status_code=404, detail="Asset or person not found")
        cursor.execute("""
            INSERT INTO asset_persons (asset_path, person_id)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
        """, (req.asset_path, req.person_id))
        conn.commit()
    finally:
        conn.close()
    return {"status": "success"}


class AiConfigWrite(BaseModel):
    provider: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout: float | None = None
    temperature: str | None = None


def ai_config_payload():
    settings = ai_settings()
    return {
        "provider": settings["provider"],
        "base_url": settings["base_url"],
        "model": settings["model"],
        "timeout": settings["timeout"],
        "temperature": "" if settings["temperature"] is None else settings["temperature"],
        "has_key": bool(settings["api_key"]),
        "ready": ai_ready(),
        "presets": PROVIDERS,
    }


@app.get("/api/ai/config")
def api_ai_config():
    """The AI settings, with the key reduced to a yes/no flag."""
    require_permission("config.manage")
    return ai_config_payload()


@app.put("/api/ai/config")
def api_save_ai_config(req: AiConfigWrite):
    """Merge one AI settings change into config.json. An empty key means "keep it"."""
    require_permission("config.manage")
    current = get_config("ai", {}) or {}
    if not isinstance(current, dict):
        current = {}
    try:
        merged = merge_ai_config(current, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    set_config("ai", merged)
    return ai_config_payload()


@app.post("/api/ai/test")
def api_test_ai(req: AiConfigWrite | None = None):
    """Try the configured endpoint with the smallest possible request."""
    require_permission("config.manage")
    settings = ai_settings()
    if req is not None:
        if req.provider:
            settings["provider"] = req.provider.strip().lower()
        if req.base_url:
            settings["base_url"] = req.base_url.strip().rstrip("/")
        if req.model:
            settings["model"] = req.model.strip()
        if req.api_key and req.api_key.strip().lower() != "clear":
            settings["api_key"] = req.api_key.strip()
        if req.temperature is not None:
            settings["temperature"] = parse_temperature(req.temperature)
    if not settings["base_url"] or not settings["model"]:
        raise HTTPException(status_code=400, detail="先填接口地址和模型名")
    if not settings["api_key"]:
        raise HTTPException(status_code=400, detail="先填密钥")
    try:
        return probe_connection(settings)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/ai/draft")
def api_ai_draft(req: DraftRequest):
    """Turn a sentence into an editable event draft. Nothing is saved here."""
    user_id = require_user_id()
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="先写一句话")
    if len(text) > 2000:
        raise HTTPException(status_code=400, detail="一次写太长了，请分成几段")

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name FROM persons WHERE user_id = %s", (user_id,))
    persons = [dict(row) for row in cursor.fetchall()]
    conn.close()

    try:
        return draft_event(text, persons)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/events")
def api_get_events():
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM life_events WHERE user_id = %s ORDER BY event_date ASC, id ASC", (user_id,))
    events = [dict(row) for row in cursor.fetchall()]
    cursor.execute("""
        SELECT ep.event_id, p.id, p.name, p.relation_type, p.notes
        FROM persons p
        JOIN event_persons ep ON p.id = ep.person_id
        WHERE p.user_id = %s
        ORDER BY p.name ASC
    """, (user_id,))
    people_by_event = {}
    for row in cursor.fetchall():
        item = dict(row)
        event_id = item.pop("event_id")
        people_by_event.setdefault(event_id, []).append(item)
    conn.close()
    for event in events:
        event["persons"] = people_by_event.get(event["id"], [])
    return events

@app.post("/api/events")
def api_create_event(req: LifeEventRequest):
    title = req.title.strip()
    category = req.category.strip()
    event_date = req.event_date.strip()
    emotion = (req.emotion or "unspecified").strip() or "unspecified"
    if not title or not event_date:
        raise HTTPException(status_code=400, detail="Title and date are required")
    if category not in ALLOWED_EVENT_CATEGORIES:
        raise HTTPException(status_code=400, detail="Unknown life event category")
    if emotion not in ALLOWED_EMOTIONS:
        raise HTTPException(status_code=400, detail="Unknown emotion")
    user_id = require_user_id()
    if duplicate_event(user_id, title, event_date):
        raise HTTPException(status_code=400, detail="同一时间已经有这段轨迹")

    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO life_events (title, category, event_date, end_date, summary, emotion, insight, place_name, user_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            title,
            category,
            event_date,
            blank_to_none(req.end_date),
            blank_to_none(req.summary),
            emotion,
            blank_to_none(req.insight),
            blank_to_none(req.place_name),
            user_id,
        ))
        event_id = cursor.fetchone()["id"]
        person_ids = sorted(set(req.person_ids))
        if person_ids:
            placeholders = ",".join(["%s"] * len(person_ids))
            cursor.execute(f"SELECT id FROM persons WHERE user_id = %s AND id IN ({placeholders})", [require_user_id(), *person_ids])
            valid_ids = {row["id"] for row in cursor.fetchall()}
            for person_id in person_ids:
                if person_id not in valid_ids:
                    continue
                cursor.execute(
                    "INSERT INTO event_persons (event_id, person_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (event_id, person_id),
                )
        conn.commit()
    finally:
        conn.close()
    return {"status": "success", "id": event_id}

class EventDatePatch(BaseModel):
    event_date: str

class MilestoneDatePatch(BaseModel):
    start_date: str

@app.patch("/api/events/{event_id}")
def api_patch_event_date(event_id: int, req: EventDatePatch):
    event_date = req.event_date.strip()
    if not event_date:
        raise HTTPException(status_code=400, detail="Date is required")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE life_events SET event_date = %s WHERE id = %s AND user_id = %s", (event_date, event_id, require_user_id()))
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    if not updated:
        raise HTTPException(status_code=404, detail="Life event not found")
    return {"status": "success"}

@app.patch("/api/milestones/{milestone_id}")
def api_patch_milestone_date(milestone_id: int, req: MilestoneDatePatch):
    start_date = req.start_date.strip()
    if not start_date:
        raise HTTPException(status_code=400, detail="Date is required")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE milestones SET start_date = %s WHERE id = %s AND user_id = %s", (start_date, milestone_id, require_user_id()))
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    if not updated:
        raise HTTPException(status_code=404, detail="Milestone not found")
    return {"status": "success"}

@app.delete("/api/events/{event_id}")
def api_delete_event(event_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM event_persons WHERE event_id = %s", (event_id,))
    cursor.execute("DELETE FROM life_events WHERE id = %s AND user_id = %s", (event_id, require_user_id()))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    if not deleted:
        raise HTTPException(status_code=404, detail="Life event not found")
    return {"status": "success"}

@app.get("/api/map")
def api_get_map_data():
    conn = get_connection()
    cursor = conn.cursor()
    
    # Get profile birth place
    cursor.execute("SELECT name, birth_date, birth_place, birth_lat, birth_lon FROM user_profile WHERE user_id = %s LIMIT 1", (require_user_id(),))
    profile = cursor.fetchone()

    # Get assets with GPS
    cursor.execute("SELECT path, file_type, shooting_time, time_confidence, latitude, longitude FROM assets WHERE user_id = %s AND latitude IS NOT NULL AND longitude IS NOT NULL", (require_user_id(),))
    assets = [dict(r) for r in cursor.fetchall()]
    
    conn.close()
    return {
        "profile": dict(profile) if profile else None,
        "assets": assets
    }


class StarPositionRequest(BaseModel):
    key: str
    x: float
    y: float

class AssetPathRequest(BaseModel):
    path: str

class AssetMilestoneRequest(BaseModel):
    path: str
    milestone_id: Optional[int] = None

class AssetPersonRemoveRequest(BaseModel):
    asset_path: str
    person_id: int

@app.get("/api/stars")
def api_get_stars():
    return list_stars()

@app.put("/api/stars")
def api_put_star(req: StarPositionRequest):
    if not req.key.strip():
        raise HTTPException(status_code=400, detail="Missing star key")
    save_star(req.key.strip(), req.x, req.y)
    return {"status": "success"}

@app.put("/api/milestones/{milestone_id}")
def api_update_milestone(milestone_id: int, req: MilestoneRequest):
    if not update_milestone(milestone_id, req.title, req.category, req.start_date, req.end_date, req.description):
        raise HTTPException(status_code=404, detail="Milestone not found")
    return {"status": "success"}

@app.delete("/api/milestones/{milestone_id}")
def api_delete_milestone(milestone_id: int):
    if not delete_milestone(milestone_id):
        raise HTTPException(status_code=404, detail="Milestone not found")
    return {"status": "success"}

@app.put("/api/persons/{person_id}")
def api_update_person(person_id: int, req: PersonRequest):
    if not update_person(person_id, req.name, req.relation_type, req.notes):
        raise HTTPException(status_code=404, detail="Person not found")
    return {"status": "success"}

@app.delete("/api/persons/{person_id}")
def api_delete_person(person_id: int):
    if not delete_person(person_id):
        raise HTTPException(status_code=404, detail="Person not found")
    return {"status": "success"}

@app.put("/api/events/{event_id}")
def api_update_event(event_id: int, req: LifeEventRequest):
    title = req.title.strip()
    category = req.category.strip()
    event_date = req.event_date.strip()
    emotion = (req.emotion or "unspecified").strip() or "unspecified"
    if not title or not event_date:
        raise HTTPException(status_code=400, detail="Title and date are required")
    if category not in ALLOWED_EVENT_CATEGORIES or emotion not in ALLOWED_EMOTIONS:
        raise HTTPException(status_code=400, detail="Unknown life event category")
    if duplicate_event(require_user_id(), title, event_date, event_id):
        raise HTTPException(status_code=400, detail="同一时间已经有这段轨迹")
    ok = update_event(event_id, {
        "title": title,
        "category": category,
        "event_date": event_date,
        "end_date": blank_to_none(req.end_date),
        "summary": blank_to_none(req.summary),
        "emotion": emotion,
        "insight": blank_to_none(req.insight),
        "place_name": blank_to_none(req.place_name),
    }, sorted(set(req.person_ids)))
    if not ok:
        raise HTTPException(status_code=404, detail="Life event not found")
    return {"status": "success", "id": event_id}

@app.delete("/api/assets")
def api_delete_asset(req: AssetPathRequest):
    if not delete_asset(req.path):
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"status": "success"}

@app.put("/api/assets/milestone")
def api_asset_milestone(req: AssetMilestoneRequest):
    if not set_asset_milestone(req.path, req.milestone_id):
        raise HTTPException(status_code=404, detail="Asset or milestone not found")
    return {"status": "success"}

@app.delete("/api/asset-person")
def api_unlink_asset_person(req: AssetPersonRemoveRequest):
    unlink_asset_person(req.asset_path, req.person_id)
    return {"status": "success"}

@app.get("/api/search")
def api_search(q: str = ""):
    query = q.strip()
    if not query:
        return []
    found = search_archive(query)
    try:
        seen = {(item["kind"], str(item["id"])) for item in found}
        for item in search_memories(query):
            key = (item["kind"], str(item["id"]))
            if key not in seen:
                found.append(item)
                seen.add(key)
    except Exception:
        pass
    return found

@app.get("/api/backup")
def api_export_backup():
    """The archive as JSON; the zip variant adds the original files."""
    return export_backup()

@app.get("/api/backup.zip")
def api_export_backup_zip():
    payload = export_backup()
    buffer = io.BytesIO()
    used = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for asset in payload.get("assets") or []:
            path = asset.get("path")
            if not path or not os.path.isfile(path):
                continue
            name = os.path.basename(path)
            stored = "files/" + name
            if stored in used:
                stored = "files/" + str(asset.get("user_id") or "me") + "-" + name
            used.add(stored)
            archive.write(path, stored)
            asset["archive_file"] = stored
        archive.writestr("backup.json", json.dumps(payload, ensure_ascii=False))
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/zip", headers={"Content-Disposition": "attachment; filename=bygone-backup.zip"})

BACKUP_DIR = os.path.join("storage", "backups")


def snapshot_before_import(user_id):
    """Write the current archive to storage/backups before an import overwrites it.

    A wrong restore was previously unrecoverable; the snapshot makes it a
    one-step rollback (the file is a normal export that can be imported back).
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path = os.path.join(BACKUP_DIR, "pre-import-%s-%s.zip" % (user_id, time.strftime("%Y%m%d-%H%M%S")))
    payload = export_backup()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("backup.json", json.dumps(payload, ensure_ascii=False))
    return path


@app.post("/api/backup.zip")
async def api_import_backup_zip(file: UploadFile = File(...)):
    user_id = require_user_id()
    raw = await file.read()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        payload = json.loads(archive.read("backup.json"))
        folder = os.path.join("storage", str(user_id), "restored")
        os.makedirs(folder, exist_ok=True)
        for asset in payload.get("assets") or []:
            stored = asset.get("archive_file")
            if not stored or stored not in archive.namelist():
                continue
            target = os.path.join(folder, os.path.basename(stored))
            with archive.open(stored) as source, open(target, "wb") as handle:
                handle.write(source.read())
            asset["path"] = os.path.abspath(target)
    snapshot = snapshot_before_import(user_id)
    import_backup(payload)
    return {"status": "success", "snapshot": snapshot}

@app.post("/api/backup")
def api_import_backup(payload: dict = Body(...)):
    try:
        snapshot = snapshot_before_import(require_user_id())
        import_backup(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "success", "snapshot": snapshot}

# Serve static frontend if exists
if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")

    VUE_INDEX = os.path.join("static", "dist", "index.html")
    LEGACY_INDEX = os.path.join("static", "index.html")

    @app.get("/")
    def read_index():
        # The Vue client is the app now. The old single-file client stays
        # reachable at /legacy until it is removed. no-store keeps a fresh build
        # from being served with an asset hash the browser no longer has, and the
        # stylesheet carries its mtime so a redesigned style.css is not masked by
        # a cached copy.
        if os.path.exists(VUE_INDEX):
            with open(VUE_INDEX, "r", encoding="utf-8") as handle:
                html = handle.read()
            try:
                version = int(os.path.getmtime(os.path.join("static", "style.css")))
            except OSError:
                version = 0
            html = html.replace(
                'href="/static/style.css"',
                'href="/static/style.css?v=%d"' % version,
            )
            return HTMLResponse(
                html, headers={"Cache-Control": "no-store, must-revalidate"}
            )
        return FileResponse(LEGACY_INDEX)

    @app.get("/legacy")
    def read_legacy_index():
        return FileResponse(LEGACY_INDEX)
else:
    @app.get("/")
    def read_root():
        return {"message": "Bygone API is running."}
