"""Cloud storage (Aliyun OSS) access.

Credentials never live in config.json: the access key id/secret are read from
the environment only, so a leaked or committed config file cannot expose them.
Non-secret settings (endpoint, bucket) may come from either place.
"""

import base64
import hashlib
import hmac
import os
from email.utils import formatdate
from urllib import request

from backend.config_store import get_config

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
    if os.environ.get(ENV_ENDPOINT):
        storage["oss_endpoint"] = os.environ[ENV_ENDPOINT]
    if os.environ.get(ENV_BUCKET):
        storage["oss_bucket"] = os.environ[ENV_BUCKET]
    # Secrets are environment-only; anything left in config is ignored on purpose.
    storage["oss_access_key_id"] = os.environ.get(ENV_KEY_ID, "")
    storage["oss_access_key_secret"] = os.environ.get(ENV_KEY_SECRET, "")
    return storage


def missing_credentials():
    """Environment variables that still need to be set."""
    return [name for name in (ENV_KEY_ID, ENV_KEY_SECRET) if not os.environ.get(name)]


def plaintext_secrets_in_config():
    """Keys that are still sitting in config.json and should be deleted."""
    storage = get_config("storage", {}) or {}
    if not isinstance(storage, dict):
        return []
    return [key for key in ("oss_access_key_id", "oss_access_key_secret") if storage.get(key)]


def _endpoint(storage):
    return str(storage.get("oss_endpoint") or "").replace("https://", "").replace("http://", "").strip().strip("/")


def _require_ready(storage):
    endpoint = _endpoint(storage)
    bucket = str(storage.get("oss_bucket") or "").strip()
    missing = missing_credentials()
    if missing:
        raise ValueError("OSS 凭证未配置，请设置环境变量：" + " / ".join(missing))
    if not endpoint or not bucket:
        raise ValueError("OSS 配置不完整：缺少 oss_endpoint 或 oss_bucket")
    return endpoint, bucket, os.environ[ENV_KEY_ID], os.environ[ENV_KEY_SECRET]


def upload_file(user_id, file_path):
    storage = storage_settings()
    if storage.get("provider") != "oss":
        # Nothing to do, and not an error: local-first is the default and the
        # background uploader calls this for every finished upload. Raising here
        # only produced noise in the logs of an installation that never asked
        # for cloud copies.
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
