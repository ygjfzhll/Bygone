import base64
import hashlib
import hmac
import os
from datetime import datetime, timezone
from email.utils import formatdate
from urllib import request

from backend.config_store import get_config


def storage_settings():
    storage = get_config("storage", {}) or {}
    if not isinstance(storage, dict):
        storage = {}
    return storage


def upload_file(user_id, file_path):
    storage = storage_settings()
    if storage.get("provider") != "oss":
        raise ValueError("存储没有设为 oss")
    endpoint = str(storage.get("oss_endpoint") or "").replace("https://", "").replace("http://", "").strip().strip("/")
    bucket = str(storage.get("oss_bucket") or "").strip()
    key_id = str(storage.get("oss_access_key_id") or "").strip()
    secret = str(storage.get("oss_access_key_secret") or "").strip()
    if not all((endpoint, bucket, key_id, secret)):
        raise ValueError("OSS 配置不完整")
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
