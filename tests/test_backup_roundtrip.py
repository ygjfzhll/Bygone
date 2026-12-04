"""Backup round trip: export, damage the archive, import, compare.

Runs against a *test* database — never point BYGONE_TEST_URL at real data.

    BYGONE_TEST_URL=http://127.0.0.1:8000 ./bin/python tests/test_backup_roundtrip.py

Exits non-zero when the restored archive does not match the exported one.
"""

import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("BYGONE_TEST_URL", "http://127.0.0.1:8000")
# The pre-import snapshot is written by the server, under the server's own
# storage/. When the server runs from a scratch directory (scripts/dev-server.sh
# does, so test uploads never land in the repository) that path is not relative
# to this process's cwd, and checking it here would fail for a reason that has
# nothing to do with backups. Point this at the server's cwd to check it anyway.
SERVER_ROOT = os.environ.get("BYGONE_SERVER_ROOT", "")
USER = "backup" + str(int(time.time()))[-6:]


def server_path(relative):
    """A server-side path as this process can open it."""
    if not relative:
        return relative
    if os.path.isabs(relative) or not SERVER_ROOT:
        return relative
    return os.path.join(SERVER_ROOT, relative.replace("\\", "/"))

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
FAIL = []


def call(path, payload=None, method="GET"):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with opener.open(request, timeout=60) as response:
            body = response.read()
            return response.status, json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        return exc.code, None


def check(label, condition, detail=""):
    if condition:
        print("  ok   " + label)
    else:
        FAIL.append(label)
        print("  FAIL " + label + ("  " + str(detail) if detail else ""))


def main():
    print("backup round trip against", BASE)

    status, _ = call("/api/register", {"username": USER, "password": "demo123456"}, "POST")
    if status != 200:
        print("register failed:", status)
        return 1

    call("/api/profile", {"name": "备份测试", "birth_date": "1990-01-01", "birth_place": "某地", "death_date": None}, "POST")
    for index in range(3):
        call("/api/events", {
            "title": "经历 %d" % index, "category": "other", "event_date": "200%d-01-01" % index,
            "emotion": "unspecified", "person_ids": [],
        }, "POST")
    call("/api/persons", {"name": "朋友甲", "relation_type": "朋友", "notes": "备注"}, "POST")
    call("/api/milestones", {"title": "阶段甲", "category": "other", "start_date": "2000-01-01", "end_date": "2003-12-31", "description": "描述"}, "POST")

    _, before_events = call("/api/events")
    _, before_profile = call("/api/profile")
    _, before_persons = call("/api/persons")
    _, before_milestones = call("/api/milestones")
    print("  导出前：%d 事件 / %d 亲友 / %d 阶段" % (len(before_events), len(before_persons), len(before_milestones)))

    status, payload = call("/api/backup")
    check("导出成功", status == 200 and payload and payload.get("version") == 1, status)

    for event in before_events:
        call("/api/events/%d" % event["id"], None, "DELETE")
    call("/api/profile", {"name": "被清空", "birth_date": None, "birth_place": "", "death_date": None}, "POST")
    _, damaged = call("/api/events")
    check("破坏步骤生效", len(damaged) == 0, len(damaged))

    status, result = call("/api/backup", payload, "POST")
    check("导入成功", status == 200, status)
    snapshot = (result or {}).get("snapshot")
    check("导入前生成了快照", bool(snapshot) and os.path.isfile(server_path(snapshot)), snapshot)

    _, after_events = call("/api/events")
    _, after_profile = call("/api/profile")
    check("事件数量一致", len(after_events) == len(before_events), (len(after_events), len(before_events)))
    check("事件标题一致", sorted(e["title"] for e in after_events) == sorted(e["title"] for e in before_events))
    check("档案恢复", after_profile and after_profile["name"] == (before_profile or {}).get("name"), after_profile)
    _, after_persons = call("/api/persons")
    check("亲友恢复", len(after_persons) == len(before_persons), (len(after_persons), len(before_persons)))
    _, after_milestones = call("/api/milestones")
    check("阶段恢复", len(after_milestones) == len(before_milestones), (len(after_milestones), len(before_milestones)))

    print("\n%d 项失败" % len(FAIL) if FAIL else "\n全部通过")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
