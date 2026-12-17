import json

import redis

from backend.settings_store import load_setting

SESSION_TTL = 72 * 60 * 60
_client = None


def _redis():
    global _client
    if _client is not None:
        return _client
    setting = load_setting("redis") or {}
    url = str(setting.get("url") or "").strip()
    if not url:
        raise RuntimeError("Redis 还没有配置")
    _client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
    return _client


def remember(token, user):
    try:
        payload = json.dumps(user, ensure_ascii=False)
        _redis().set("bygone:session:" + token, payload, ex=SESSION_TTL)
    except (redis.RedisError, RuntimeError):
        return


def recall(token):
    if not token:
        return None
    try:
        raw = _redis().get("bygone:session:" + token)
    except (redis.RedisError, RuntimeError):
        return None
    if not raw:
        return None
    return json.loads(raw)


def forget(token):
    if not token:
        return
    try:
        _redis().delete("bygone:session:" + token)
    except (redis.RedisError, RuntimeError):
        return
