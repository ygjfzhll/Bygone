"""Cloud storage (Aliyun OSS) access.

The endpoint, bucket, and access keys are read from the database setting named
"storage". Environment variables can still override a deployment when needed.
"""

import base64
import hashlib
import hmac
import os
from email.utils import formatdate
from urllib import request

ENV_ENDPOINT = "BYGONE_OSS_ENDPOINT"
ENV_BUCKET = "BYGONE_OSS_BUCKET"
ENV_KEY_ID = "BYGONE_OSS_ACCESS_KEY_ID"
ENV_KEY_SECRET = "BYGONE_OSS_ACCESS_KEY_SECRET"


def storage_settings():
    from backend.settings_store import seed_setting
    storage = seed_setting("storage") or {}
    if not isinstance(storage, dict):
        storage = {}
    storage = dict(storage)
    for key, env_name in (
        ("oss_endpoint", ENV_ENDPOINT),
        ("oss_bucket", ENV_BUCKET),
        ("oss_access_key_id", ENV_KEY_ID),
        ("oss_access_key_secret", ENV_KEY_SECRET),
    ):
        if os.environ.get(env_name):
            storage[key] = os.environ[env_name]
    return storage


def missing_credentials():
    storage = storage_settings()
    missing = []
    if not str(storage.get("oss_access_key_id") or "").strip():
        missing.append("oss_access_key_id")
    if not str(storage.get("oss_access_key_secret") or "").strip():
        missing.append("oss_access_key_secret")
    return missing


def plaintext_secrets_in_config():
    return []


def _endpoint(storage):
    return str(storage.get("oss_endpoint") or "").replace("https://", "").replace("http://", "").strip().strip("/")


def _require_ready(storage):
    endpoint = _endpoint(storage)
    bucket = str(storage.get("oss_bucket") or "").strip()
    key_id = str(storage.get("oss_access_key_id") or "").strip()
    secret = str(storage.get("oss_access_key_secret") or "").strip()
    missing = [name for name, value in (("oss_access_key_id", key_id), ("oss_access_key_secret", secret)) if not value]
    if missing:
        raise ValueError("OSS 凭证未配置：" + " / ".join(missing))
    if not endpoint or not bucket:
        raise ValueError("OSS 配置不完整：缺少 oss_endpoint 或 oss_bucket")
    return endpoint, bucket, key_id, secret


def upload_file(user_id, file_path):
    storage = storage_settings()
    if storage.get("provider") != "oss":
        return None
    endpoint, bucket, key_id, secret = _require_ready(storage)
    if not os.path.isfile(file_path):
        raise ValueError("本机文件不存在")

    name = os.path.basename(file_path)
    digest = hashlib.sha1(file_path.encode("utf-8")).hexdigest()[:12]
    object_key = f"bygone/{user_id}/{digest}-{name}"
    with open(file_path, "rb") as handle:
        body = handle.read()
    content_type = "application/octet-stream"
    date = formatdate(timeval=None, localtime=False, usegmt=True)
    canonical = f"PUT\n\n{content_type}\n{date}\n/{bucket}/{object_key}"
    signature = base64.b64encode(hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha1).digest()).decode("ascii")
    url = f"https://{bucket}.{endpoint}/{object_key}"
    req = request.Request(url, data=body, method="PUT")
    req.add_header("Date", date)
    req.add_header("Content-Type", content_type)
    req.add_header("Authorization", f"OSS {key_id}:{signature}")
    with request.urlopen(req, timeout=120) as response:
        if response.status not in (200, 201):
            raise ValueError(f"OSS 返回 {response.status}")
    return object_key


def open_stored_file(object_key):
    storage = storage_settings()
    if storage.get("provider") != "oss" or not object_key:
        raise ValueError("没有云端文件")
    endpoint, bucket, key_id, secret = _require_ready(storage)
    date = formatdate(timeval=None, localtime=False, usegmt=True)
    canonical = f"GET\n\n\n{date}\n/{bucket}/{object_key}"
    signature = base64.b64encode(hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha1).digest()).decode("ascii")
    url = f"https://{bucket}.{endpoint}/{object_key}"
    req = request.Request(url, method="GET")
    req.add_header("Date", date)
    req.add_header("Authorization", f"OSS {key_id}:{signature}")
    return request.urlopen(req, timeout=60)
