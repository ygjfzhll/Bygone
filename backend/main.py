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
from backend.documents import read_document
from backend.database import init_db, get_connection
from backend.scanner import scan_directory, SUPPORTED_IMAGE_EXTS, SUPPORTED_VIDEO_EXTS
from backend.thumbs import ensure_thumb, nearest_width
from backend.ai import PROVIDERS, ai_config, ai_ready, ai_settings, draft_document, draft_event, merge_model, model_by_id, parse_temperature, probe_connection, public_models, save_models
from backend.scan_jobs import scan_jobs
from backend.admin_ops import cancel_public_share, force_logout, list_actions, model_usage, online_sessions, public_shares, record_action, storage_report, system_status
from backend.oss_store import missing_credentials, open_stored_file, storage_settings, upload_file, plaintext_secrets_in_config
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
from backend.settings_store import load_setting, save_setting
from backend.accounts import bind_request_user, clear_session_cookie, ensure_admin, login_user, logout_user, create_user, delete_user, active_user_count, list_users, register_user, require_admin, require_permission, require_user_id, reset_user_password, set_session_cookie, delete_my_account, export_my_data, set_user_disabled, set_user_role, OPEN_PATHS, COOKIE
from backend import invites as invite_gate
from backend import ratelimit
from backend import uploads as upload_flow
from backend.limits import public_limits
from backend.quota import ai_remaining, ai_reset_at, storage_headroom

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


# Reachable without a session: the auth endpoints themselves (accounts.OPEN_PATHS),
# read-only share pages, and the caps a login form needs before anyone is
# signed in (does registration want an invite code? how big may a file be?).
PUBLIC_PREFIXES = ("/api/shared/",)
PUBLIC_PATHS = {"/api/limits", "/api/invites/check"}

# Methods that change something. Reads are not limited: a biography page fires
# dozens of GETs and throttling them would look like a broken app.
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Routes with a dedicated, tighter bucket; the generic write bucket skips them
# so one action is never charged twice. `/api/uploads/...` joins them because a
# chunked upload is many PUTs for one file: charging each part to the generic
# write bucket would lock a 200 MB video out halfway through.
SPECIALLY_GUARDED = {"/api/login", "/api/register", "/api/ai/draft", "/api/nodes/media"}
SPECIALLY_GUARDED_PREFIXES = ("/api/uploads",)


@app.middleware("http")
async def account_middleware(request: Request, call_next):
    # Bound first, exactly as before: require_user_id() reads the ContextVar
    # this sets, so every route depends on it running.
    user = bind_request_user(request)
    path = request.url.path
    if path.startswith("/api"):
        open_path = path in OPEN_PATHS or path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)
        if not open_path and not user:
            return JSONResponse({"detail": "请先登录"}, status_code=401)
        if request.method in WRITE_METHODS and path not in SPECIALLY_GUARDED \
                and not path.startswith(SPECIALLY_GUARDED_PREFIXES):
            # A signed-in caller is limited per account, an anonymous one per
            # IP; otherwise one flooded account would lock out its own user
            # from a second device, or a NAT would share one bucket.
            identity = user["id"] if user else ratelimit.client_ip(request)
            try:
                ratelimit.guard(request, "write", identity)
            except HTTPException as exc:
                # Raised inside middleware, so FastAPI's handlers never see it;
                # build the same 429 by hand.
                return JSONResponse({"detail": exc.detail}, status_code=429, headers=exc.headers)
    return await call_next(request)

class AccountRequest(BaseModel):
    username: str
    password: str
    invite: Optional[str] = None


class InviteRequest(BaseModel):
    count: int = 1
    uses: int = 1
    days: int = 30


class InviteCheckRequest(BaseModel):
    code: str


class UploadInitRequest(BaseModel):
    filename: str
    size: int
    sha256: Optional[str] = None
    node_key: Optional[str] = None

SECRET_KEYS = {"database_dsn", "oss_access_key_secret", "password", "password_hash"}

# Per-section secrets, so a write to one of these sections can tell "leave this
# alone" (an empty string echoed back from a masked GET) from "clear it".
SECRET_MASKS = {
    "storage": ("oss_access_key_id", "oss_access_key_secret"),
    "ai": ("api_key",),
}


def _mask_section(section, keys):
    values = dict(section)
    for key in keys:
        if values.get(key):
            values[key] = ""
    return values


def public_config():
    """The whole config with every secret replaced by "".

    Nothing ever needs to read a secret back over HTTP: the code that uses them
    reads them from disk or from the environment. Returning them only creates a
    way to lose them — one stolen admin session would otherwise be worth a
    stolen cloud-storage key, and a settings form that round-trips this payload
    would republish the secret into its own text field.
    """
    data = load_config()
    hidden = {}
    for key, value in data.items():
        if key in SECRET_KEYS:
            hidden[key] = ""
        elif key in SECRET_MASKS and isinstance(value, dict):
            hidden[key] = _mask_section(value, SECRET_MASKS[key])
        else:
            hidden[key] = value
    return hidden


def _masked(data):
    """A response body shaped exactly like public_config()'s output."""
    hidden = dict(data)
    for key, value in hidden.items():
        if key in SECRET_KEYS:
            hidden[key] = ""
        elif key in SECRET_MASKS and isinstance(value, dict):
            hidden[key] = _mask_section(value, SECRET_MASKS[key])
    return hidden

@app.post("/api/register")
def api_register(req: AccountRequest, request: Request):
    # Rate limit first, gate second. The opposite order reads better in the
    # success path (a burst of code-less attempts gets the reason that actually
    # applies), but it leaves invite-code guessing completely unthrottled: every
    # guess would be answered by the cheap 403 before the counter ever moved, so
    # an attacker could try codes at line rate forever. Throttling is the more
    # fundamental protection and it costs nothing to run first.
    try:
        ratelimit.guard(request, "register")
        if not invite_gate.registration_open() and not (req.invite or "").strip():
            raise HTTPException(status_code=403, detail="注册需要一个邀请码")
        user, token = register_user(req.username, req.password, req.invite)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    response = JSONResponse(user)
    set_session_cookie(response, token)
    return response

@app.post("/api/login")
def api_login(req: AccountRequest, request: Request):
    username = (req.username or "").strip()
    # A lock-out is checked before any password work: that is the whole point,
    # the expensive PBKDF2 hash must not run for a locked account.
    locked = ratelimit.login_lock_remaining(request, username)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=ratelimit.LOCKED_MESSAGE,
            headers={"Retry-After": str(locked)},
        )
    # Then the cheap sliding window, then the hash. The same flood that would
    # otherwise burn CPU on 200k PBKDF2 rounds is stopped here instead.
    try:
        ratelimit.guard(request, "login")
    except HTTPException:
        raise
    try:
        user, token = login_user(username, req.password)
    except ValueError as exc:
        failures = ratelimit.login_failure(request, username)
        remaining = ratelimit.login_lock_remaining(request, username)
        detail = str(exc)
        if remaining:
            detail = ratelimit.LOCKED_MESSAGE
        elif failures >= 3:
            detail = "%s（还可以试 %d 次）" % (detail, max(0, ratelimit.LOGIN_MAX_FAILURES - failures))
        raise HTTPException(
            status_code=429 if remaining else 400,
            detail=detail,
            headers={"Retry-After": str(remaining)} if remaining else None,
        )
    ratelimit.login_success(request, username)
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

@app.get("/api/me/export")
def api_export_me():
    return export_my_data()

class PasswordConfirm(BaseModel):
    password: str

@app.post("/api/me/delete")
def api_delete_me(req: PasswordConfirm):
    try:
        delete_my_account(req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    response = JSONResponse({"status": "success"})
    clear_session_cookie(response)
    return response

@app.get("/api/config")
def api_get_config():
    require_permission("config.manage")
    # public_config masks every secret, and this is the only read path that
    # answers with config. Returning the real OSS secret and AI key would turn
    # one stolen admin session into a stolen cloud-storage key — and a settings
    # form that round-trips this payload would republish the secret into its own
    # text field.
    return public_config()


def _merge_masked(section_name, incoming):
    """Overlay `incoming` on the stored section, keeping any secret left blank.

    A masked GET returns "" for secrets, so a round-tripped form would otherwise
    write "" over the real value and silently disable OSS or AI. An empty string
    therefore means "unchanged", not "clear it" — clearing is a deliberate edit
    of config.json on the server, which is where the secret lives anyway.
    """
    current = load_config().get(section_name) or {}
    if not isinstance(current, dict):
        current = {}
    merged = dict(current)
    for key, value in dict(incoming or {}).items():
        if key in SECRET_MASKS.get(section_name, ()) and value == "":
            continue
        merged[key] = value
    return merged


@app.post("/api/config")
def api_add_config(req: ConfigWrite):
    require_permission("config.manage")
    try:
        return _masked(add_config(req.key, req.value))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/config")
def api_set_config(req: ConfigWrite):
    require_permission("config.manage")
    value = req.value
    # The storage and ai sections are written as a whole by the settings form,
    # so a blank secret in the payload has to mean "keep what is on disk".
    if req.key in SECRET_MASKS and isinstance(value, dict):
        value = _merge_masked(req.key, value)
    try:
        saved = _masked(set_config(req.key, value))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    record_action("修改系统设置", req.key)
    return saved

@app.delete("/api/config/{key}")
def api_delete_config(key: str):
    require_permission("config.manage")
    try:
        # Masked like every other config response: a successful DELETE used to
        # echo the whole surviving config with the real secrets in it, which is
        # the one moment nobody is looking at the screen.
        return _masked(delete_config(key))
    except KeyError:
        raise HTTPException(status_code=404, detail="Config key not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class NewUserRequest(BaseModel):
    username: str
    password: str

class PasswordResetRequest(BaseModel):
    password: str

@app.get("/api/admin/overview")
def api_admin_overview():
    return {"active_users": active_user_count(), "online": online_sessions(), "storage": storage_report(), "models": model_usage(), "status": system_status()}

@app.delete("/api/admin/sessions/{user_id}")
def api_force_logout(user_id: int):
    return {"removed": force_logout(user_id)}

@app.get("/api/admin/shares")
def api_public_shares():
    return {"shares": public_shares()}

@app.delete("/api/admin/shares/{share_id}")
def api_cancel_public_share(share_id: int):
    if not cancel_public_share(share_id):
        raise HTTPException(status_code=404, detail="公开分享不存在")
    return {"status": "success"}

@app.get("/api/admin/actions")
def api_admin_actions():
    return {"actions": list_actions()}

class DisableRequest(BaseModel):
    disabled: bool
    reason: str = ""


@app.put("/api/users/{user_id}/disabled")
def api_disable_user(user_id: int, req: DisableRequest):
    try:
        if not set_user_disabled(user_id, req.disabled, req.reason):
            raise HTTPException(status_code=404, detail="用户不存在")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "success"}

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
    record_action("重设密码", str(user_id))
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
    # Abandoned chunk directories are disk nobody will ever ask for again; a
    # restart is the natural moment to collect them.
    swept = upload_flow.sweep_stale_sessions()
    if swept:
        print("[bygone] cleared %d abandoned upload session(s)" % swept)
    for key in plaintext_secrets_in_config():
        print("[bygone] warning: config/config.json still contains " + key + "; it is ignored, delete it and use the BYGONE_OSS_* environment variables")
    # The loud version of the same honesty the upload endpoints apply. Saying
    # `provider: "oss"` with no key exported is the state that silently loses
    # every cloud copy: the background worker gets an exception per file, the
    # local copy stays, and nothing anywhere tells the operator. One line at
    # boot costs nothing and is the difference between "it went to the cloud"
    # and "it looks like it went to the cloud".
    storage = storage_settings()
    if storage.get("provider") == "oss":
        absent = missing_credentials()
        if absent:
            print("[bygone] warning: storage.provider is 'oss' but database settings are missing: "
                  + " / ".join(absent))
        else:
            print("[bygone] cloud copies on: bucket=%s endpoint=%s"
                  % (storage.get("oss_bucket"), storage.get("oss_endpoint")))
    else:
        print("[bygone] storage is local only; uploads are not copied to any cloud bucket")


@app.post("/api/upload-oss")
def api_upload_oss():
    """Hand every not-yet-uploaded file to the background OSS worker.

    This used to push each file inline, so a library of a few hundred photos
    held one HTTP request open for minutes and timed out. It also used to be
    reachable by any signed-in account, which quietly contradicts the
    "local first" promise; it now needs config.manage, because copying the
    whole archive to a cloud bucket is an operator decision, not a user action.
    """
    require_permission("config.manage")
    user_id = require_user_id()
    storage = storage_settings()
    if storage.get("provider") != "oss":
        # Answering "queued 412 files" while every one of them is about to be
        # rejected would be a lie. Local storage is the default and the point.
        raise HTTPException(status_code=400, detail="当前存储是本地的，没有可上传的云端目标")
    absent = missing_credentials()
    if absent:
        raise HTTPException(status_code=400, detail="OSS 凭证未配置：" + " / ".join(absent))
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT path, object_key FROM assets WHERE user_id = %s", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    queued = 0
    skipped = 0
    missing = []
    for row in rows:
        if row.get("object_key"):
            skipped += 1
            continue
        if not os.path.exists(row["path"]):
            missing.append(os.path.basename(row["path"]))
            continue
        upload_flow.queue_oss_upload(user_id, row["path"])
        queued += 1
    return {"queued": queued, "skipped": skipped, "missing": missing[:8], "pending": upload_flow.oss_queue_depth()}


@app.post("/api/nodes/media")
def api_node_media(request: Request, node_key: str = Form(...), files: List[UploadFile] = File(...)):
    """Attach media to a node. Small batches only; big files go to /api/uploads.

    This used to `await upload.read()` the whole file into memory, cap nothing,
    resolve a name clash with one retry and then overwrite, skip EXIF so the
    photo never landed on the timeline, and push to OSS inline inside the
    request. All five are now `upload_flow.save_small_upload`, which streams to
    disk, dedupes by content hash, reads EXIF, warms the thumbnail, and queues
    OSS on a background thread.

    Sync route on purpose. Starlette has already parsed the multipart body and
    spooled each upload (small ones in memory, big ones to disk), so
    `upload.file` is an ordinary blocking file object and FastAPI runs this
    handler in a threadpool where blocking is fine. An async generator cannot be
    handed to a sync writer, and draining it into a list first would put the
    whole file back in memory — the exact thing this rewrite was for.

    The reply separates `saved` from `oss_queued`. "Saved" means "is in the
    archive", which is true on a local-only install too; without the second
    number the caller cannot tell a file that reached the bucket from one that
    never left this disk. `oss_configured` says which world we are in, so the
    UI can stop promising a cloud copy it is not going to make.
    """
    user_id = require_user_id()
    ratelimit.guard(request, "upload", user_id)
    saved = 0
    errors = []
    deduped = 0
    oss_queued = 0
    for upload in files:
        name = os.path.basename(upload.filename or "memory")

        def chunks(handle=upload.file):
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                yield chunk

        try:
            result = upload_flow.save_small_upload(user_id, name, chunks(), node_key)
            saved += 1
            if result.get("deduped"):
                deduped += 1
            # Counted separately from `saved` because "saved" means "is in the
            # archive", which is true for a local-only install too. Without this
            # the caller cannot tell a file that reached the cloud from one that
            # never left this disk.
            if result.get("oss_queued"):
                oss_queued += 1
        except ValueError as exc:
            errors.append("%s：%s" % (name, exc))
        except Exception as exc:
            errors.append("%s：%s" % (name, exc))
    return {
        "saved": saved,
        "deduped": deduped,
        "oss_queued": oss_queued,
        "oss_configured": upload_flow.oss_configured(),
        "errors": errors[:6],
    }


@app.post("/api/uploads")
def api_upload_init(req: UploadInitRequest, request: Request):
    """Open a chunked upload. Answers `status: "instant"` when this exact
    content is already in the archive, which is what makes a re-import free."""
    user_id = require_user_id()
    ratelimit.guard(request, "upload", user_id)
    try:
        return upload_flow.init_upload(user_id, req.filename, req.size, req.sha256, req.node_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/uploads/{upload_id}")
def api_upload_status(upload_id: str):
    """Which parts are already on disk. The client calls this to resume."""
    try:
        return upload_flow.get_upload(upload_id, require_user_id())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.put("/api/uploads/{upload_id}/parts/{part_number}")
async def api_upload_part(upload_id: str, part_number: int, request: Request):
    """Receive one chunk as a raw octet-stream body.

    Raw rather than multipart because the chunk is already exactly the bytes we
    want: wrapping 4 MB in a form encoding buys nothing and costs a copy. The
    body is streamed to a temporary file with a hard ceiling, so a client that
    lies about the part size cannot grow the heap.
    """
    user_id = require_user_id()
    ratelimit.guard(request, "upload", user_id)
    try:
        temporary, ceiling, number = upload_flow.begin_part(upload_id, user_id, part_number)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    written = 0
    try:
        with open(temporary, "wb") as handle:
            async for chunk in request.stream():
                written += len(chunk)
                if written > ceiling:
                    raise ValueError("分片 %d 太大了（最多 %d 字节）" % (number, ceiling))
                handle.write(chunk)
        received = upload_flow.finish_part(upload_id, user_id, number, temporary, written, ceiling)
    except ValueError as exc:
        upload_flow.discard_part(temporary)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        upload_flow.discard_part(temporary)
        raise
    return {"upload_id": upload_id, "part": number, "parts_received": received}


@app.post("/api/uploads/{upload_id}/complete")
def api_upload_complete(upload_id: str):
    """Merge, verify the declared hash, index, thumbnail, queue OSS."""
    user_id = require_user_id()
    try:
        return upload_flow.complete_upload(upload_id, user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.delete("/api/uploads/{upload_id}")
def api_upload_cancel(upload_id: str):
    try:
        upload_flow.cancel_upload(upload_id, require_user_id())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {"status": "cancelled"}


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


class AiModelWrite(BaseModel):
    name: str | None = None
    role: str | None = None
    provider: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout: float | None = None
    enabled: bool | None = None


def _stored_models():
    return ai_config()["models"]


@app.get("/api/ai/models")
def api_ai_models():
    require_permission("config.manage")
    return {"models": public_models()}


@app.post("/api/ai/models")
def api_add_ai_model(req: AiModelWrite):
    require_permission("config.manage")
    try:
        created = merge_model({"role": "primary", "provider": "custom", "timeout": 30}, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not created.get("base_url") or not created.get("model"):
        raise HTTPException(status_code=400, detail="先填写地址和模型名")
    models = _stored_models()
    models.append(created)
    save_models(models)
    record_action("新增模型", created.get("name") or created.get("model"))
    return {"models": public_models()}


@app.put("/api/ai/models/{model_id}")
def api_update_ai_model(model_id: str, req: AiModelWrite):
    require_permission("config.manage")
    current = model_by_id(model_id)
    if not current:
        raise HTTPException(status_code=404, detail="模型不存在")
    try:
        updated = merge_model(current, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    models = [updated if item["id"] == model_id else item for item in _stored_models()]
    save_models(models)
    record_action("修改模型", updated.get("name") or updated.get("model"))
    return {"models": public_models()}


@app.delete("/api/ai/models/{model_id}")
def api_delete_ai_model(model_id: str):
    require_permission("config.manage")
    current = model_by_id(model_id)
    models = [item for item in _stored_models() if item["id"] != model_id]
    if not current:
        raise HTTPException(status_code=404, detail="模型不存在")
    save_models(models)
    record_action("删除模型", current.get("name") or current.get("model"))
    return {"models": public_models()}


@app.post("/api/ai/models/{model_id}/test")
def api_test_ai_model(model_id: str, req: AiModelWrite | None = None):
    require_permission("config.manage")
    current = model_by_id(model_id)
    if not current:
        raise HTTPException(status_code=404, detail="模型不存在")
    settings = dict(current)
    if req is not None:
        try:
            settings = merge_model(current, req.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if not settings.get("base_url") or not settings.get("model"):
        raise HTTPException(status_code=400, detail="先填写地址和模型名")
    if not settings.get("api_key"):
        raise HTTPException(status_code=400, detail="先填写密钥")
    try:
        return probe_connection(settings)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/ai/config")
def api_ai_config():
    """The AI settings, with the key reduced to a yes/no flag."""
    require_permission("config.manage")
    return ai_config_payload()


@app.put("/api/ai/config")
def api_save_ai_config(req: AiConfigWrite):
    """Merge one AI settings change into config.json. An empty key means "keep it"."""
    require_permission("config.manage")
    current = load_setting("ai") or get_config("ai", {}) or {}
    if not isinstance(current, dict):
        current = {}
    try:
        merged = merge_ai_config(current, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    save_setting("ai", merged)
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


class DocumentDraftRequest(BaseModel):
    text: str

@app.post("/api/ai/document")
async def api_ai_document(file: UploadFile = File(...)):
    require_user_id()
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文档不能超过 10 MB")
    try:
        text = read_document(file.filename, content)
        return draft_document(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.post("/api/ai/draft")
def api_ai_draft(req: DraftRequest, request: Request):
    """Turn a sentence into an editable event draft. Nothing is saved here.

    Two caps apply and they behave differently on purpose. The per-minute rate
    is a flood guard and answers 429. The daily quota is a cost guard, and
    running out of it still returns a draft — from the local parser — because a
    user who typed a sentence should get a sentence back.
    """
    user_id = require_user_id()
    ratelimit.guard(request, "ai", user_id)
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
        return draft_event(text, persons, user_id=user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/ai/quota")
def api_ai_quota():
    """Remaining AI drafts today, plus where the storage meter stands."""
    user_id = require_user_id()
    remaining, used, quota = ai_remaining(user_id)
    total, spent, free = storage_headroom(user_id)
    return {
        "ai": {
            "quota": quota,
            "used": used,
            "remaining": remaining,
            "unlimited": quota <= 0,
            # Only meaningful when there is a meter at all; with it off there is
            # nothing that resets.
            "reset_at": ai_reset_at() if quota > 0 else None,
        },
        "storage": {
            "quota": total, "used": spent, "free": free, "unlimited": total <= 0,
            "quota_mb": round(total / (1024 * 1024), 1) if total > 0 else None,
            "used_mb": round(spent / (1024 * 1024), 1),
        },
        "oss_pending": upload_flow.oss_queue_depth(),
    }


@app.get("/api/limits")
def api_public_limits():
    """Caps a signed-out client needs: whether registration wants an invite and
    how large a file may be. Safe to call anonymously, and says nothing about
    any account."""
    return {
        "limits": public_limits(),
        "registration_open": invite_gate.registration_open(),
    }


@app.post("/api/invites/check")
def api_check_invite(req: InviteCheckRequest):
    """Validate a code without spending it, so the register form can say
    "这个邀请码不对" before the user has typed a password."""
    return invite_gate.check_code(req.code)


@app.get("/api/invites")
def api_list_invites():
    require_permission("user.manage")
    return {"invites": invite_gate.list_invites(), "pending": invite_gate.pending_count()}


@app.post("/api/invites")
def api_create_invites(req: InviteRequest):
    require_permission("user.manage")
    try:
        return {"invites": invite_gate.create_invites(require_user_id(), req.count, req.uses, req.days)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/invites/{invite_id}")
def api_revoke_invite(invite_id: int):
    require_permission("user.manage")
    try:
        return invite_gate.revoke(invite_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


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

    @app.get("/admin")
    def read_admin():
        path = os.path.join("static", "admin.html")
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail="管理端还没有准备好")
        return FileResponse(path, headers={"Cache-Control": "no-store"})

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
