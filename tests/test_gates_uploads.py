"""Gates, quotas and chunked upload — end to end against a running server.

    ./scripts/dev-server.sh          # one window
    BYGONE_TEST_URL=http://127.0.0.1:8010 ./scripts/selftest.sh

or run this file on its own:

    BYGONE_TEST_URL=http://127.0.0.1:8010 \
    BYGONE_TEST_CONFIG=/tmp/bygone-test/config.http.json \
    BYGONE_TEST_ADMIN=root BYGONE_TEST_ADMIN_PASSWORD=root-test-123 \
    ./bin/python tests/test_gates_uploads.py

The config file is rewritten mid-run on purpose: every cap is read from disk on
each request, so flipping `require_invite` or `ai_daily_quota` here proves the
operator path works without a restart. Point BYGONE_TEST_CONFIG at a throwaway
file, never at the real config/config.json.

Group [2] needs a schema with no users in it, which a server already serving an
archive cannot provide, so it opens its own scratch schema through
BYGONE_BOOT_DSN and drives the accounts/invites modules directly. Without that
group the first-account exemption — the thing that lets the product bootstrap at
all, and the thing that was broken — would go untested.

No pytest: one line per check, non-zero exit if any group fails.
"""

import hashlib
import http.cookiejar
import http.server
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

BASE = os.environ.get("BYGONE_TEST_URL", "http://127.0.0.1:8010").rstrip("/")
CONFIG = os.environ.get("BYGONE_TEST_CONFIG", "")
ADMIN = os.environ.get("BYGONE_TEST_ADMIN", "root")
ADMIN_PASSWORD = os.environ.get("BYGONE_TEST_ADMIN_PASSWORD", "root-test-123")
# The server runs with its cwd somewhere outside the repo (dev-server.sh uses
# /tmp/bygone-test/run) so that test uploads never land in the real storage/.
# Anything the server reports as a relative path has to be resolved against that
# directory before this process can stat it.
SERVER_ROOT = os.environ.get("BYGONE_SERVER_ROOT", "")
SUFFIX = str(int(time.time()))[-6:]

PASS = 0
FAIL = []


def server_path(relative):
    """A server-side relative path, as this process can open it."""
    if not relative or os.path.isabs(relative) or not SERVER_ROOT:
        return relative
    return os.path.join(SERVER_ROOT, relative.replace("\\", "/"))


def check(label, condition, detail=""):
    global PASS
    if condition:
        PASS += 1
        print("  ok   " + label)
    else:
        FAIL.append(label)
        print("  FAIL " + label + ("  " + str(detail)[:300] if detail else ""))


PUBLIC_LIMIT_KEYS = ("require_invite", "max_upload_mb", "upload_part_mb", "storage_quota_mb", "ai_daily_quota")


def _read_config():
    if not CONFIG:
        raise RuntimeError("BYGONE_TEST_CONFIG is required")
    with open(CONFIG, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_config(data):
    temporary = CONFIG + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(temporary, CONFIG)


def patch_config(**sections):
    """Merge top-level config sections into the test config file, on disk.

    Every cap and every AI setting is read from this file on each request, so
    writing it is how these tests change server behaviour without a restart.
    """
    data = _read_config()
    for key, value in sections.items():
        if isinstance(value, dict):
            section = data.get(key) or {}
            section.update(value)
            data[key] = section
        else:
            data[key] = value
    _write_config(data)
    return data


def set_limits(**kwargs):
    """Rewrite the limits section of the test config, then prove it landed.

    The server picks the edit up on the next request because load_config() reads
    the file on every call — which is also what this check demonstrates.

    Reading it back is not decoration. If the process answering BASE is not the
    one reading this file (a leftover server from an earlier session still bound
    to the port, or a wrong BYGONE_CONFIG), then every quota and gate check below
    would keep passing or failing for reasons that have nothing to do with the
    code, and the run would look meaningful while testing nothing. The public
    keys go back through /api/limits and a mismatch is reported as a failure.
    The rate keys are not published, so they cannot be verified this way.
    """
    patch_config(limits=kwargs)

    visible = {key: value for key, value in kwargs.items() if key in PUBLIC_LIMIT_KEYS}
    if not visible:
        return
    status, payload = Client().call("/api/limits")
    reported = (payload.get("limits") or {}) if isinstance(payload, dict) else {}
    for key, want in visible.items():
        check(
            "配置改动被服务器读到（%s=%s）" % (key, want),
            status == 200 and reported.get(key) == want,
            "/api/limits 报的是 %r，说明 %s 上应答的进程读的不是 %s" % (reported, BASE, CONFIG),
        )


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, payload=None, method="GET", raw=None, content_type=None, timeout=60):
        if raw is not None:
            data = raw
        else:
            data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(BASE + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", content_type or "application/json")
        try:
            with self.opener.open(request, timeout=timeout) as response:
                body = response.read()
                if not body:
                    return response.status, None
                try:
                    return response.status, json.loads(body)
                except ValueError:
                    return response.status, body
        except urllib.error.HTTPError as exc:
            body = exc.read()
            try:
                return exc.code, json.loads(body)
            except Exception:
                return exc.code, body[:200]

    def post_multipart(self, path, fields, files):
        """files: list of (field_name, filename, bytes). Hand-rolled because
        there is no requests/httpx in this virtualenv."""
        boundary = "----bygone" + hashlib.md5(path.encode()).hexdigest()[:16]
        buffer = io.BytesIO()
        for name, value in fields.items():
            buffer.write(("--" + boundary + "\r\n").encode())
            buffer.write(('Content-Disposition: form-data; name="%s"\r\n\r\n' % name).encode())
            buffer.write((str(value) + "\r\n").encode())
        for name, filename, blob in files:
            buffer.write(("--" + boundary + "\r\n").encode())
            buffer.write(
                ('Content-Disposition: form-data; name="%s"; filename="%s"\r\n' % (name, filename)).encode("utf-8")
            )
            buffer.write(b"Content-Type: application/octet-stream\r\n\r\n")
            buffer.write(blob)
            buffer.write(b"\r\n")
        buffer.write(("--" + boundary + "--\r\n").encode())
        return self.call(
            path, method="POST", raw=buffer.getvalue(),
            content_type="multipart/form-data; boundary=" + boundary, timeout=120,
        )


def make_jpeg(width=640, height=480, seed=1, when="2008:07:01 10:20:30"):
    """A real JPEG carrying a shooting time. Tag 306 is the top-level 'DateTime';
    a camera writes 36867 'DateTimeOriginal' into the Exif sub-IFD instead, and
    the scanner is expected to prefer that one, so both are exercised below."""
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for x in range(width):
        for y in range(height):
            pixels[x, y] = ((x * seed) % 256, (y * seed) % 256, ((x + y) * seed) % 256)
    exif = Image.Exif()
    if when:
        exif[306] = when
    blob = io.BytesIO()
    image.save(blob, format="JPEG", quality=88, exif=exif)
    return blob.getvalue()


def make_jpeg_sub_ifd(width=640, height=480, seed=1, when="2011:03:09 18:05:00"):
    """Same, but with the time only in the Exif sub-IFD (36867 DateTimeOriginal).

    This is the shape a real camera produces, and the one the scanner used to
    miss: reading IFD0 alone finds nothing there and silently falls back to the
    file mtime with time_confidence='inferred'.
    """
    from backend.scanner import EXIF_SUB_IFD

    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for x in range(width):
        for y in range(height):
            pixels[x, y] = ((x * seed) % 256, ((y + seed) * 3) % 256, ((x * y) + seed) % 256)
    exif = Image.Exif()
    sub = exif.get_ifd(EXIF_SUB_IFD)
    sub[36867] = when
    blob = io.BytesIO()
    image.save(blob, format="JPEG", quality=88, exif=exif)
    return blob.getvalue()


def sha256_of(blob):
    return hashlib.sha256(blob).hexdigest()


def chunked_upload(client, filename, blob, sha256=None, node_key=None, declare_size=None, part_size=None):
    """Drive the whole session; returns (init_payload, [part results], complete result)."""
    size = len(blob) if declare_size is None else declare_size
    status, init = client.call("/api/uploads", {
        "filename": filename, "size": size, "sha256": sha256 or sha256_of(blob), "node_key": node_key,
    }, "POST")
    if status != 200 or not isinstance(init, dict):
        return init, [], None
    if init.get("status") == "instant":
        return init, [], None
    declared_part = part_size or int(init["part_bytes"])
    parts = []
    for index in range(int(init["parts_expected"])):
        start = index * declared_part
        chunk = blob[start:start + declared_part]
        code, result = client.call(
            "/api/uploads/%s/parts/%d" % (init["upload_id"], index + 1),
            method="PUT", raw=chunk, content_type="application/octet-stream",
        )
        parts.append((code, result))
        if code != 200:
            return init, parts, None
    code, done = client.call("/api/uploads/%s/complete" % init["upload_id"], None, "POST")
    return init, parts, done


def asset_row(path):
    """Read one asset row straight from the database the server is using."""
    from backend.database import get_connection

    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT path, file_type, shooting_time, time_confidence, content_hash, size_bytes, origin, node_key, user_id "
            "FROM assets WHERE path = %s", (path,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def bootstrap_check():
    """Prove the first account needs no invite, on a schema that has no users.
    The running server cannot show this: its schema already has an archive in it.
    A scratch schema is dropped and recreated here. BYGONE_BOOT_DSN may be given
    with or without a search_path option — either way the schema the tables land
    in is `bygone_boot`, and the plain part of the DSN is what runs CREATE SCHEMA.
    """
    given = os.environ.get("BYGONE_BOOT_DSN", "")
    if not given:
        given = os.environ.get("BYGONE_DSN", "")
    if not given and CONFIG:
        with open(CONFIG, "r", encoding="utf-8") as handle:
            given = str(json.load(handle).get("database_dsn", ""))
    if not given:
        print("  skip 自举测试（没有 BYGONE_BOOT_DSN，也推不出 DSN）")
        return
    if not CONFIG:
        print("  skip 自举测试（没有 BYGONE_TEST_CONFIG）")
        return

    # Two connections, deliberately different: CREATE SCHEMA needs a search_path
    # that does not point at the schema being created, while init_db() and every
    # registration after it must land inside bygone_boot. Building the tables in
    # public instead would silently write into the real archive.
    plain = given.split("?")[0]
    dsn = plain + "?options=-csearch_path%3Dbygone_boot%2Cpublic"

    scratch = os.path.join(os.path.dirname(CONFIG) or os.getcwd(), "boot.json")
    with open(CONFIG, "r", encoding="utf-8") as handle:
        base = json.load(handle)
    base["database_dsn"] = dsn
    base["admin_username"] = "bootroot"
    base["admin_password"] = "boot-test-123"
    # The gate has to be closed here or the whole group proves nothing: with
    # require_invite off, registration_open() is True no matter how many users
    # exist, and "the first account is exempt" becomes an unfalsifiable claim.
    # selftest.sh hands us the gate-open config on purpose, so force it.
    base.setdefault("limits", {})["require_invite"] = True
    with open(scratch, "w", encoding="utf-8") as handle:
        json.dump(base, handle, ensure_ascii=False, indent=2)

    previous_config = os.environ.get("BYGONE_CONFIG")
    previous_dsn = os.environ.get("BYGONE_DSN")
    os.environ["BYGONE_CONFIG"] = scratch
    os.environ["BYGONE_DSN"] = dsn
    try:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(plain, row_factory=dict_row, autocommit=True) as conn:
            cursor = conn.cursor()
            cursor.execute("DROP SCHEMA IF EXISTS bygone_boot CASCADE")
            cursor.execute("CREATE SCHEMA bygone_boot")

        for name in ("backend.config_store", "backend.database", "backend.accounts", "backend.invites"):
            sys.modules.pop(name, None)
        from backend import accounts, database, invites

        database.init_db()
        check("空库时 registration_open 为真", invites.registration_open() is True)
        check("空库时闸门是关着的", invites.gate_enabled() is True)
        user, token = accounts.register_user("solo" + SUFFIX, "demo123456")
        check("空库时首个账号不需要邀请码", bool(token) and user.get("username") == "solo" + SUFFIX, user)
        # Both calls are qualified with the schema, because registration_open()
        # counts users and an unqualified COUNT(*) would fall through to public
        # — which has real accounts in it, so it would report "not empty" and
        # the gate would look permanently closed no matter what happens here.
        with psycopg.connect(dsn, row_factory=dict_row) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) AS n FROM bygone_boot.users")
            check("账号确实建在了 bygone_boot 里", cursor.fetchone()["n"] == 1, "users 行数不是 1")
            cursor.execute("SELECT COUNT(*) AS n FROM bygone_boot.invites")
            check("空库自举没有烧掉任何邀请码", cursor.fetchone()["n"] == 0)
        check("建号后 registration_open 变假", invites.registration_open() is False)
        try:
            accounts.register_user("second" + SUFFIX, "demo123456")
            check("第二个账号没有邀请码应该失败", False, "竟然注册成功了")
        except ValueError as exc:
            check("第二个账号没有邀请码被拒", "邀请码" in str(exc), exc)
        code = invites.create_invites(user["id"], count=1, uses=1, days=7)[0]["code"]
        second, token2 = accounts.register_user("second-" + SUFFIX, "demo123456", code)
        check("带上邀请码就能注册第二个", bool(token2) and second.get("username") == "second-" + SUFFIX, second)
        accounts.ensure_admin()
        check("ensure_admin 在已有库上不炸", True)
    finally:
        for name in ("backend.config_store", "backend.database", "backend.accounts", "backend.invites"):
            sys.modules.pop(name, None)
        if previous_config is None:
            os.environ.pop("BYGONE_CONFIG", None)
        else:
            os.environ["BYGONE_CONFIG"] = previous_config
        if previous_dsn is None:
            os.environ.pop("BYGONE_DSN", None)
        else:
            os.environ["BYGONE_DSN"] = previous_dsn
        try:
            os.remove(scratch)
        except OSError:
            pass


class _StubAIHandler(http.server.BaseHTTPRequestHandler):
    """A canned OpenAI-compatible /chat/completions endpoint.

    The AI daily budget is only charged when a model actually answers
    (`ai_record` runs after `call_ai` succeeds, on purpose: a refused or broken
    call must not eat the user's day). So exercising that budget end to end
    requires a call that succeeds — and the test config points `ai` at a local
    provider so the suite never spends money or needs the network. This stub is
    the smallest thing that makes the paid path reachable.
    """

    calls = 0

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        type(self).calls += 1
        content = json.dumps({
            "items": [{
                "title": "翻墙去网吧",
                "category": "other",
                "event_date": "2008-07-01",
                "summary": "桩回答，用来证明模型这条路走通了",
                "emotion": "joy",
                "place_name": "县城",
                "insight": "",
            }]
        }, ensure_ascii=False)
        body = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": content}}]
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # the suite prints its own lines


def start_ai_stub():
    """Bind the stub to an ephemeral port on loopback; returns (server, port)."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _StubAIHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def main():
    print("gates + chunked upload against", BASE)

    # ---------------------------------------------------------------- public caps
    print("\n[1] 匿名可读的上限信息")
    anon = Client()
    status, payload = anon.call("/api/limits")
    check("/api/limits 匿名可访问", status == 200, status)
    limits = payload.get("limits") if isinstance(payload, dict) else None
    check("返回 require_invite", isinstance(limits, dict) and "require_invite" in limits, payload)
    check("返回分片大小", isinstance(limits, dict) and limits.get("upload_part_mb", 0) > 0, payload)
    check("公开上限里没有暴露限流阈值",
          isinstance(limits, dict) and not any(k.endswith("_rate") for k in limits), limits)
    status, _ = anon.call("/api/events")
    check("未登录读事件仍然 401", status == 401, status)

    # ---------------------------------------------------------------- bootstrap
    print("\n[2] 空库自举：首个账号不需要邀请码")
    bootstrap_check()

    # ---------------------------------------------------------------- invite gate
    print("\n[3] 邀请码闸门")
    set_limits(require_invite=True)
    status, body = anon.call("/api/register", {"username": "noinvite" + SUFFIX, "password": "demo123456"}, "POST")
    check("库里已有人时没有邀请码注册被拒 403", status == 403, (status, body))

    admin = Client()
    status, body = admin.call("/api/login", {"username": ADMIN, "password": ADMIN_PASSWORD}, "POST")
    check("管理员能登录", status == 200 and isinstance(body, dict) and body.get("is_admin"), (status, body))

    status, created = admin.call("/api/invites", {"count": 2, "uses": 1, "days": 7}, "POST")
    check("管理员能生成邀请码", status == 200 and len(created.get("invites", [])) == 2, (status, created))
    codes = [item["code"] for item in created.get("invites", [])]

    status, body = anon.call("/api/invites/check", {"code": codes[0]}, "POST")
    check("校验邀请码不消耗它", status == 200 and body.get("ok") is True, (status, body))
    status, body = anon.call("/api/invites/check", {"code": "ZZZZZZZZ"}, "POST")
    check("不存在的邀请码校验失败", status == 200 and body.get("ok") is False, (status, body))

    invited = Client()
    status, body = invited.call("/api/register", {
        "username": "invited" + SUFFIX, "password": "demo123456", "invite": codes[0],
    }, "POST")
    check("带邀请码可以注册", status == 200, (status, body))
    check("新账号是成员而不是管理员",
          status == 200 and body.get("is_admin") is False and body.get("permissions") == ["archive.use"], body)

    reuse = Client()
    status, body = reuse.call("/api/register", {
        "username": "reuse" + SUFFIX, "password": "demo123456", "invite": codes[0],
    }, "POST")
    check("用完的邀请码不能再用", status == 400, (status, body))

    status, body = reuse.call("/api/register", {
        "username": "reuse2" + SUFFIX, "password": "demo123456", "invite": codes[1],
    }, "POST")
    check("第二个邀请码可用", status == 200, (status, body))

    status, listing = admin.call("/api/invites")
    check("邀请码列表能看到使用者", status == 200 and any(
        (item.get("used_by") or []) for item in listing.get("invites", [])), listing)
    check("列表里带 active 与剩余次数", status == 200 and all(
        "active" in item and "uses_left" in item for item in listing.get("invites", [])), listing)

    status, _ = invited.call("/api/invites")
    check("普通成员看不到邀请码列表", status == 403, status)

    status, revoked = admin.call("/api/invites", {"count": 1, "uses": 5, "days": 1}, "POST")
    revoke_id = revoked["invites"][0]["id"]
    status, _ = admin.call("/api/invites/%d" % revoke_id, None, "DELETE")
    check("邀请码可以作废", status == 200, status)
    status, body = anon.call("/api/invites/check", {"code": revoked["invites"][0]["code"]}, "POST")
    check("作废后校验失败", status == 200 and body.get("ok") is False, body)

    status, body = admin.call("/api/invites", {"count": 1, "uses": 1, "days": -1}, "POST")
    check("days<=0 表示不过期",
          status == 200 and body["invites"][0].get("expires_at") in (None, ""), body)
    status, body = admin.call("/api/invites", {"count": 999, "uses": 999, "days": 7}, "POST")
    check("生成数量被夹到上限", status == 200 and len(body.get("invites", [])) <= 50, len(body.get("invites", [])))

    set_limits(require_invite=False)
    status, body = anon.call("/api/limits")
    check("关掉闸门后 registration_open 为真",
          status == 200 and isinstance(body, dict) and body.get("registration_open") is True, body)
    open_client = Client()
    status, body = open_client.call("/api/register", {"username": "open" + SUFFIX, "password": "demo123456"}, "POST")
    check("关掉闸门后不需要邀请码", status == 200, (status, body))
    set_limits(require_invite=True)
    status, body = anon.call("/api/limits")
    check("开回闸门后 registration_open 为假",
          status == 200 and isinstance(body, dict) and body.get("registration_open") is False, body)

    # ---------------------------------------------------------------- login lockout
    print("\n[4] 登录限流与锁定")
    brute = Client()
    locked_at = None
    for attempt in range(12):
        status, body = brute.call("/api/login", {"username": "invited" + SUFFIX, "password": "wrong-password"}, "POST")
        if status == 429:
            locked_at = attempt + 1
            break
    check("连续失败后返回 429", locked_at is not None, "12 次都没有被拦")
    check("锁定前几次给的是 401 而不是 429", locked_at is not None and locked_at > 1, locked_at)
    status, body = brute.call("/api/login", {"username": "invited" + SUFFIX, "password": "demo123456"}, "POST")
    check("锁定期间连正确密码也被拒", status == 429, (status, body))
    check("429 带 Retry-After 提示", isinstance(body, dict) and bool(body.get("detail")), body)

    flood = Client()
    # The gate is off here on purpose: with it on, every code-less attempt is
    # answered 403 before the counter is consulted, so 429 could never appear and
    # the check would be measuring the wrong thing. Rate limiting has to be
    # provable on its own terms.
    set_limits(require_invite=False, register_rate=3)
    codes_seen = set()
    for _ in range(20):
        status, _ = flood.call("/api/register", {"username": "x", "password": "y"}, "POST")
        codes_seen.add(status)
    check("注册接口有速率限制", 429 in codes_seen, sorted(codes_seen))
    # Raised, not restored to the shipping default: the flood above left ~20 hits
    # sitting in a 300-second window that no API can clear, and later groups still
    # need to register a stranger. The throttle itself was proven one line up.
    set_limits(register_rate=500, require_invite=True)

    # ---------------------------------------------------------------- chunked upload
    print("\n[5] 分片上传")
    uploader = invited
    blob = make_jpeg(900, 600, seed=7, when="2008:07:01 10:20:30")
    digest = sha256_of(blob)
    filename = "暑假翻墙去网吧%s.jpg" % SUFFIX
    thumbs_before = thumb_snapshot()
    init, parts, done = chunked_upload(uploader, filename, blob)
    check("init 返回 pending", isinstance(init, dict) and init.get("status") == "pending", init)
    check("分片数量正确", isinstance(init, dict) and len(parts) == int(init.get("parts_expected", -1)), parts)
    check("每一片都 200", all(code == 200 for code, _ in parts), parts)
    check("complete 返回 done", isinstance(done, dict) and done.get("status") == "done", done)

    stored = done.get("asset_path") if isinstance(done, dict) else None
    check("返回了 assets 路径", bool(stored), done)
    check("路径是仓库相对形态（storage/...）",
          bool(stored) and stored.startswith("storage" + os.sep) or (bool(stored) and stored.startswith("storage/")), stored)
    check("文件名带摘要前缀，不会与同名文件相撞",
          bool(stored) and os.path.basename(stored).startswith(digest[:16]), stored)
    row = asset_row(stored) if stored else None
    check("assets 行已写入", row is not None, stored)
    if row:
        check("记录了 content_hash", row.get("content_hash") == digest, row.get("content_hash"))
        check("记录了 size_bytes", int(row.get("size_bytes") or 0) == len(blob), row.get("size_bytes"))
        check("解析出了 EXIF 时间", row.get("shooting_time") == "2008:07:01 10:20:30", row.get("shooting_time"))
        check("时间来源标记为 exif", row.get("time_confidence") == "exif", row.get("time_confidence"))
        check("来源标记为 upload", row.get("origin") == "upload", row.get("origin"))
        check("归属上传者", row.get("user_id") is not None, row.get("user_id"))
    check("缩略图已预热（上传完成时就已经建好，不是等到请求才建）",
          bool(stored) and bool(thumb_snapshot() - thumbs_before), stored)

    status, _ = uploader.call("/api/media/thumb?path=%s&w=240" % urllib.parse.quote(stored or ""))
    check("缩略图接口能取到", status == 200, status)
    status, _ = uploader.call("/api/media/file?path=%s" % urllib.parse.quote(stored or ""))
    check("原图接口能取到", status == 200, status)

    print("\n[6] 相机的 EXIF 子目录里的时间也要认")
    camera = make_jpeg_sub_ifd(800, 600, seed=9, when="2011:03:09 18:05:00")
    init_c, parts_c, done_c = chunked_upload(uploader, "相机直出%s.jpg" % SUFFIX, camera)
    path_c = done_c.get("asset_path") if isinstance(done_c, dict) else None
    row_c = asset_row(path_c) if path_c else None
    check("子 IFD 里的 DateTimeOriginal 被读到",
          bool(row_c) and row_c.get("shooting_time") == "2011:03:09 18:05:00", row_c)
    check("不是退回文件时间", bool(row_c) and row_c.get("time_confidence") == "exif", row_c)

    print("\n[7] 同一个文件再传一次应该秒传")
    init2, parts2, done2 = chunked_upload(uploader, "重复" + filename, blob)
    check("命中去重返回 instant", isinstance(init2, dict) and init2.get("status") == "instant", init2)
    check("instant 没有产生分片", parts2 == [], parts2)
    check("instant 指回已有的那份",
          isinstance(init2, dict) and init2.get("asset_path") == stored, init2.get("asset_path"))

    print("\n[8] 校验和不匹配要被发现")
    other = make_jpeg(300, 300, seed=11)
    status, init3 = uploader.call("/api/uploads", {
        "filename": "坏校验%d.jpg" % int(time.time()), "size": len(other), "sha256": "0" * 64,
    }, "POST")
    check("假校验和能开会话", status == 200, (status, init3))
    if status == 200 and init3.get("status") == "pending":
        part_size = int(init3["part_bytes"])
        for index in range(int(init3["parts_expected"])):
            chunk = other[index * part_size:(index + 1) * part_size]
            uploader.call("/api/uploads/%s/parts/%d" % (init3["upload_id"], index + 1),
                          method="PUT", raw=chunk, content_type="application/octet-stream")
        status, body = uploader.call("/api/uploads/%s/complete" % init3["upload_id"], None, "POST")
        check("校验不过时拒绝入库", status == 400, (status, body))
        status, body = uploader.call("/api/uploads/" + init3["upload_id"])
        check("会话被标成 error 而不是留在 pending",
              status == 200 and body.get("status") == "error", body)
        row_bad = asset_row(body.get("asset_path") or "") if isinstance(body, dict) else None
        check("坏文件没有进 assets", row_bad is None, row_bad)

    print("\n[9] 断点续传")
    # Shrunk to 1 MB per part so an ordinary test image spans several chunks.
    # Part size is read from config when a session opens, not at import time, so
    # this takes effect immediately — and the group doubles as proof of that.
    set_limits(upload_part_mb=1)
    big = b"".join(make_jpeg(1400, 1000, seed=seed) for seed in range(3, 11))
    status, init4 = uploader.call("/api/uploads", {
        "filename": "大文件%d.jpg" % int(time.time()), "size": len(big), "sha256": sha256_of(big),
    }, "POST")
    check("多片文件能开上传会话", status == 200 and init4.get("status") == "pending", (status, init4))
    if status == 200 and init4.get("status") == "pending":
        part_size = int(init4["part_bytes"])
        expected = int(init4["parts_expected"])
        check("片数按分片大小算对", expected >= 2, expected)
        # Upload the last part first: order must not matter.
        status_last, _ = uploader.call("/api/uploads/%s/parts/%d" % (init4["upload_id"], expected),
                                       method="PUT", raw=big[(expected - 1) * part_size:],
                                       content_type="application/octet-stream")
        check("乱序传最后一片被接受", status_last == 200, status_last)
        status, state = uploader.call("/api/uploads/" + init4["upload_id"])
        check("能查到已收到的分片", status == 200 and state.get("parts_received") == [expected], state)
        check("缺片时 complete 被拒", uploader.call(
            "/api/uploads/%s/complete" % init4["upload_id"], None, "POST")[0] == 400)
        for index in range(1, expected):
            uploader.call("/api/uploads/%s/parts/%d" % (init4["upload_id"], index),
                          method="PUT", raw=big[(index - 1) * part_size:index * part_size],
                          content_type="application/octet-stream")
        status, done4 = uploader.call("/api/uploads/%s/complete" % init4["upload_id"], None, "POST")
        check("补齐后能完成", status == 200 and done4.get("status") == "done", (status, done4))
        if status == 200:
            check("合并后大小一致", int(done4.get("size") or 0) == len(big), done4.get("size"))
    set_limits(upload_part_mb=4)

    print("\n[10] 分片大小与文件大小的边界")
    tiny = make_jpeg(60, 40, seed=2)
    status, init5 = uploader.call("/api/uploads", {
        "filename": "小图%d.jpg" % int(time.time()), "size": len(tiny), "sha256": sha256_of(tiny),
    }, "POST")
    check("小于一片的文件也能上传", status == 200 and init5.get("parts_expected") == 1, (status, init5))
    if status == 200 and init5.get("status") == "pending":
        status, _ = uploader.call("/api/uploads/%s/parts/1" % init5["upload_id"], method="PUT",
                                  raw=tiny, content_type="application/octet-stream")
        check("唯一一片写入成功", status == 200, status)
        status, body = uploader.call("/api/uploads/%s/parts/2" % init5["upload_id"], method="PUT",
                                     raw=tiny, content_type="application/octet-stream")
        check("超出范围的分片号被拒", status == 400, (status, body))
        status, body = uploader.call("/api/uploads/%s/parts/0" % init5["upload_id"], method="PUT",
                                     raw=tiny, content_type="application/octet-stream")
        check("第 0 片被拒", status == 400, (status, body))
        status, done5 = uploader.call("/api/uploads/%s/complete" % init5["upload_id"], None, "POST")
        check("小文件能完成", status == 200 and done5.get("status") == "done", (status, done5))

    status, body = uploader.call("/api/uploads", {
        "filename": "超大%d.jpg" % int(time.time()), "size": 9 * 1024 * 1024 * 1024,
    }, "POST")
    check("超过单文件上限被拒", status == 400, (status, body))
    status, body = uploader.call("/api/uploads", {
        "filename": "不是媒体%d.exe" % int(time.time()), "size": 1024,
    }, "POST")
    check("不支持的扩展名被拒", status == 400, (status, body))
    status, body = uploader.call("/api/uploads", {
        "filename": "../../etc/passwd%s.jpg" % SUFFIX, "size": len(tiny), "sha256": sha256_of(tiny),
    }, "POST")
    path_traversal = None
    if status == 200 and isinstance(body, dict) and body.get("status") == "pending":
        _, _, done_trav = chunked_upload(uploader, "../../etc/passwd%s.jpg" % SUFFIX, tiny)
        path_traversal = done_trav.get("asset_path") if isinstance(done_trav, dict) else None
    check("文件名里的 ../ 不会跑出 storage/",
          path_traversal is None or (".." not in path_traversal and path_traversal.startswith("storage")),
          path_traversal)

    print("\n[11] 别人的上传任务动不了")
    set_limits(require_invite=False)
    stranger = Client()
    status, body = stranger.call("/api/register", {"username": "stranger" + SUFFIX, "password": "demo123456"}, "POST")
    check("闸门关掉时陌生人能注册", status == 200, (status, body))
    set_limits(require_invite=True)
    status, body = stranger.call("/api/uploads", {
        "filename": "陌生人%d.jpg" % int(time.time()), "size": len(tiny),
        "sha256": sha256_of(make_jpeg(70, 50, seed=31)),
    }, "POST")
    check("陌生人能开自己的上传会话", status == 200, (status, body))
    if isinstance(body, dict) and body.get("status") == "pending":
        theirs = body["upload_id"]
        check("读别人的上传任务被拒 403", uploader.call("/api/uploads/" + theirs)[0] == 403)
        check("往别人的任务写分片被拒 403", uploader.call(
            "/api/uploads/%s/parts/1" % theirs, method="PUT", raw=tiny,
            content_type="application/octet-stream")[0] == 403)
        check("完成别人的任务被拒 403", uploader.call(
            "/api/uploads/%s/complete" % theirs, None, "POST")[0] == 403)
        check("取消别人的任务被拒 403", uploader.call("/api/uploads/" + theirs, None, "DELETE")[0] == 403)
        status, still = stranger.call("/api/uploads/" + theirs)
        check("主人自己仍然能读", status == 200 and still.get("parts_received") == [], still)

    # ---------------------------------------------------------------- AI quota
    print("\n[12] AI 每日配额")
    # config.test.json points `ai` at a local provider so the suite never spends
    # money or needs the network. That also makes the budget structurally
    # unreachable: draft_event returns before the quota check whenever ai_ready()
    # is false, and ai_record only runs after a call that actually succeeded. A
    # stub gateway on loopback is the only way to exercise the paid path.
    stub, stub_port = start_ai_stub()
    previous_ai = _read_config().get("ai") or {}
    try:
        patch_config(ai={
            "provider": "custom",
            "base_url": "http://127.0.0.1:%d/v1" % stub_port,
            "model": "stub",
            "api_key": "stub-key",
            "timeout": 5,
            "temperature": 0.2,
        })
        set_limits(ai_daily_quota=2)
        _StubAIHandler.calls = 0
        status, budget = uploader.call("/api/ai/quota")
        check("能读到配额", status == 200 and budget.get("ai", {}).get("quota") == 2, (status, budget))
        check("配额里带 reset_at", status == 200 and bool(budget.get("ai", {}).get("reset_at")), budget)
        engines = []
        for _ in range(3):
            status, draft = uploader.call("/api/ai/draft", {"text": "2008年夏天我和陈默翻墙去网吧"}, "POST")
            engines.append(draft.get("engine") if isinstance(draft, dict) else status)
        check("每次都返回 200", len(engines) == 3 and all(isinstance(e, str) for e in engines), engines)
        check("配额内真的打到了模型", engines[:2] == ["ai", "ai"], engines)
        check("超出配额后回退本地解析", engines[-1] == "local-quota", engines)
        check("配额用尽时不再调用模型", _StubAIHandler.calls == 2, _StubAIHandler.calls)
        status, draft = uploader.call("/api/ai/draft", {"text": "2008年夏天我和陈默翻墙去网吧"}, "POST")
        check("配额用尽仍然返回草稿", status == 200 and isinstance(draft, dict) and bool(draft.get("items")), status)
        if isinstance(draft, dict):
            check("草稿里说明了原因", any("AI" in note for note in draft.get("notes", [])), draft.get("notes"))
            check("草稿带上了剩余配额", isinstance(draft.get("ai_quota"), dict)
                  and draft["ai_quota"].get("remaining") == 0, draft.get("ai_quota"))
        check("回退的那次也没有偷偷调用模型", _StubAIHandler.calls == 2, _StubAIHandler.calls)
    finally:
        stub.shutdown()
        stub.server_close()
        # Restored by replacement, not merge: leaving the stub's base_url behind
        # would point later groups at a port nothing is listening on.
        data = _read_config()
        data["ai"] = previous_ai
        _write_config(data)
    set_limits(ai_daily_quota=20)
    status, budget = uploader.call("/api/ai/quota")
    check("配额改回 20 后立刻生效", status == 200 and budget.get("ai", {}).get("quota") == 20, budget)

    # ---------------------------------------------------------------- storage quota
    print("\n[13] 存储配额")
    set_limits(storage_quota_mb=1)
    status, budget = uploader.call("/api/ai/quota")
    check("能看到已用空间", status == 200 and budget.get("storage", {}).get("quota") == 1024 * 1024, budget)
    check("已用空间大于 0（前面传过照片）",
          status == 200 and int(budget.get("storage", {}).get("used", 0)) > 0, budget.get("storage"))
    fresh = make_jpeg(1600, 1200, seed=17)
    status, body = uploader.call("/api/uploads", {
        "filename": "超配额%d.jpg" % int(time.time()), "size": len(fresh), "sha256": sha256_of(fresh),
    }, "POST")
    check("超过存储配额被拒并给出数字",
          status == 400 and "存储空间" in str((body or {}).get("detail", "")), (status, body))
    set_limits(storage_quota_mb=2048)
    status, budget = uploader.call("/api/ai/quota")
    check("配额放宽后又能传", status == 200 and budget.get("storage", {}).get("quota") == 2048 * 1024 * 1024, budget)

    # ---------------------------------------------------------------- node media + oss guard
    print("\n[14] 节点上传与 OSS 闸门")
    small = make_jpeg(200, 150, seed=19)
    status, body = uploader.post_multipart("/api/nodes/media", {"node_key": "birth"},
                                           [("files", "节点图%d.jpg" % int(time.time()), small)])
    check("节点上传仍然可用", status == 200 and body.get("saved") == 1, (status, body))
    status, body = uploader.post_multipart("/api/nodes/media", {"node_key": "birth"},
                                           [("files", "节点图B%d.jpg" % int(time.time()), small),
                                            ("files", "节点图C%d.jpg" % int(time.time()), small)])
    check("一次传两张时第二张被认成重复", status == 200 and body.get("deduped", 0) >= 1, body)
    status, body = uploader.call("/api/upload-oss", None, "POST")
    check("普通成员不能再整库推云端", status == 403, (status, body))
    status, body = admin.call("/api/upload-oss", None, "POST")
    # Local storage is the default, so the honest answer is "there is nowhere to
    # push to", not "queued 400 files" that would all be rejected a moment later.
    check("管理员在本地存储下被明确告知没有云端目标",
          status == 400 and "本地" in str((body or {}).get("detail", "")), (status, body))

    print("\n[15] 中间件没有误伤读接口")
    for _ in range(30):
        status, _ = uploader.call("/api/events")
        if status != 200:
            break
    check("连续 30 次读接口不被限流", status == 200, status)
    for _ in range(30):
        status, _ = uploader.call("/api/limits")
        if status != 200:
            break
    check("连续 30 次匿名读上限不被限流", status == 200, status)

    print("\n[16] 上传接口不撒谎：说清楚文件到底在哪儿")
    set_limits(upload_part_mb=4)
    honest = make_jpeg(400, 300, seed=71)
    init_h, parts_h, done_h = chunked_upload(uploader, "说清楚位置%d.jpg" % int(time.time()), honest)
    check("本地部署下 complete 明说没有排队上云",
          done_h.get("status") == "done" and done_h.get("oss_queued") is False, done_h)
    check("complete 说清楚这台机器有没有配云端",
          done_h.get("oss_configured") is False, done_h)
    status, body = uploader.post_multipart("/api/nodes/media", {"node_key": "birth"},
                                           [("files", "节点图%d.jpg" % int(time.time()), honest)])
    check("节点上传也报 oss_queued / oss_configured",
          status == 200 and body.get("oss_queued") == 0 and body.get("oss_configured") is False,
          (status, body))

    print("\n[17] 配置里的密钥不会从写接口漏出去")
    # Written through the API rather than set_limits(): this is exactly the path
    # that used to echo the stored secret back in the response body.
    secret_id = "LTAI-TEST-%s" % SUFFIX
    secret_value = "SUPER-SECRET-%s" % SUFFIX
    status, body = admin.call("/api/config", {"key": "storage", "value": {
        "provider": "local", "oss_endpoint": "oss-cn-test.aliyuncs.com", "oss_bucket": "bygone-test",
        "oss_access_key_id": secret_id, "oss_access_key_secret": secret_value}}, "PUT")
    leaked = [needle for needle in (secret_id, secret_value) if needle in json.dumps(body)]
    check("写配置的回执不带密钥", status == 200 and not leaked, (status, leaked, body))
    check("回执里 storage 段是打了码的形状",
          isinstance(body.get("storage"), dict) and body["storage"].get("oss_access_key_secret") == "",
          body.get("storage"))
    status, body = admin.call("/api/config")
    leaked = [needle for needle in (secret_id, secret_value) if needle in json.dumps(body)]
    check("读配置也不带密钥", status == 200 and not leaked, (status, leaked))
    # A settings form round-trips what it was shown, so blanks mean "unchanged" —
    # otherwise saving an unrelated field would wipe the credentials.
    admin.call("/api/config", {"key": "storage", "value": {
        "provider": "oss", "oss_endpoint": "oss-cn-test.aliyuncs.com", "oss_bucket": "bygone-test",
        "oss_access_key_id": "", "oss_access_key_secret": ""}}, "PUT")
    # Read the stored section back from disk rather than through the API: the API
    # answer is masked on purpose, so it cannot be used to prove what was kept.
    with open(CONFIG, "r", encoding="utf-8") as _handle:
        kept = (json.load(_handle).get("storage") or {})
    check("表单回传空密钥不会抹掉已存的密钥",
          kept.get("oss_access_key_id") == secret_id and kept.get("oss_access_key_secret") == secret_value,
          {k: ("<set>" if v else "<empty>") for k, v in kept.items() if "key" in k or "secret" in k})
    check("同一次提交里的非密钥改动照样生效",
          kept.get("provider") == "oss" and kept.get("oss_bucket") == "bygone-test", kept)
    admin.call("/api/config", {"key": "storage", "value": {
        "provider": "local", "oss_endpoint": "", "oss_bucket": "",
        "oss_access_key_id": "", "oss_access_key_secret": ""}}, "PUT")
    status, body = uploader.call("/api/config")
    check("普通成员读不到配置", status in (401, 403), (status, body))

    print("\n%d 项通过，%d 项失败" % (PASS, len(FAIL)))
    if FAIL:
        print("失败项:")
        for item in FAIL:
            print("  -", item)
        return 1
    return 0


def thumb_snapshot():
    """The set of filenames in the server's thumbnail cache right now.

    Comparing snapshots before and after an upload is the only honest way to
    prove prewarming from here: backend.thumbs.cache_path() hashes the asset
    path *string* together with the file's mtime, so a process whose cwd differs
    from the server's computes a different token for the same file and can never
    predict the name. Listing the directory sidesteps that, and unlike
    GET /api/media/thumb it cannot be satisfied by a thumbnail built lazily on
    demand — which is the whole point of checking that prewarming happened.
    """
    folder = server_path(os.path.join("storage", "thumbs"))
    try:
        return set(os.listdir(folder))
    except OSError:
        return set()


if __name__ == "__main__":
    sys.exit(main())
