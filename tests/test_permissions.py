"""Permission matrix: two members and one visitor must not see each other's data.

Runs against a *test* database — never point BYGONE_TEST_URL at real data.

    BYGONE_TEST_URL=http://127.0.0.1:8000 ./bin/python tests/test_permissions.py

No pytest dependency: this prints one line per check and exits non-zero on the
first failure, so it works in a bare virtualenv.
"""

import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("BYGONE_TEST_URL", "http://127.0.0.1:8000")
SUFFIX = str(int(time.time()))[-6:]

PASS = 0
FAIL = []


def check(label, condition, detail=""):
    global PASS
    if condition:
        PASS += 1
        print("  ok   " + label)
    else:
        FAIL.append(label)
        print("  FAIL " + label + ("  " + str(detail) if detail else ""))


class Client:
    def __init__(self):
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(self, path, payload=None, method="GET"):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(BASE + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(request, timeout=30) as response:
                body = response.read()
                return response.status, json.loads(body) if body else None
        except urllib.error.HTTPError as exc:
            body = exc.read()
            try:
                return exc.code, json.loads(body)
            except Exception:
                return exc.code, None

    def register(self, username):
        return self.call("/api/register", {"username": username, "password": "demo123456"}, "POST")

    def login(self, username):
        return self.call("/api/login", {"username": username, "password": "demo123456"}, "POST")


def make_user(name, title, date):
    client = Client()
    status, _ = client.register(name)
    assert status == 200, (name, status)
    client.call("/api/profile", {"name": name, "birth_date": date, "birth_place": "测试", "death_date": None}, "POST")
    status, event = client.call("/api/events", {
        "title": title, "category": "other", "event_date": date, "emotion": "unspecified", "person_ids": [],
    }, "POST")
    client.call("/api/persons", {"name": title + "的朋友", "relation_type": "朋友", "notes": None}, "POST")
    _, events = client.call("/api/events")
    return client, events[0]["id"]


def main():
    print("permission matrix against", BASE)
    alice, alice_event = make_user("alice" + SUFFIX, "alice 的经历", "2001-01-01")
    bob, bob_event = make_user("bob" + SUFFIX, "bob 的经历", "2002-02-02")
    carol, _ = make_user("carol" + SUFFIX, "carol 的经历", "2003-03-03")
    visitor = Client()

    print("\n[1] 事件隔离")
    _, events = alice.call("/api/events")
    check("alice 只看到自己的事件", [e["title"] for e in events] == ["alice 的经历"], events)
    check("alice 看不到 bob 的事件", all(e["id"] != bob_event for e in events))

    print("\n[2] 档案隔离")
    _, profile = alice.call("/api/profile")
    check("alice 读到的是自己的档案", profile and profile["name"] == "alice" + SUFFIX)
    _, carol_profile = carol.call("/api/profile")
    check("carol 读不到 alice 的档案", carol_profile and carol_profile["name"] == "carol" + SUFFIX)

    print("\n[3] 写操作隔离")
    status, _ = alice.call("/api/events/%d" % bob_event, {"title": "被篡改", "category": "other", "event_date": "2002-02-02", "emotion": "unspecified", "person_ids": []}, "PUT")
    check("alice 改不了 bob 的事件", status in (403, 404), status)
    status, _ = alice.call("/api/events/%d" % bob_event, None, "DELETE")
    check("alice 删不了 bob 的事件", status in (403, 404), status)
    _, bob_events = bob.call("/api/events")
    check("bob 的事件没有被改动", [e["title"] for e in bob_events] == ["bob 的经历"], bob_events)

    _, alice_persons = alice.call("/api/persons")
    _, bob_persons = bob.call("/api/persons")
    status, _ = alice.call("/api/persons/%d" % bob_persons[0]["id"], None, "DELETE")
    check("alice 删不了 bob 的亲友", status in (403, 404), status)

    print("\n[4] 管理员接口")
    status, _ = alice.call("/api/users")
    check("普通用户进不了用户管理", status == 403, status)

    print("\n[5] 分享")
    status, share = bob.call("/api/shares", {"visibility": "public", "username": None, "start_date": None, "end_date": None}, "POST")
    check("公开分享可以创建", status == 200 and share.get("token"), share)
    token = share.get("token") if share else "nope"
    status, payload = visitor.call("/api/shared/" + token)
    check("匿名访客能看公开分享", status == 200 and payload and len(payload.get("events", [])) == 1, status)
    status, payload = carol.call("/api/shared/" + token)
    check("其他成员也能看公开分享", status == 200, status)
    status, _ = visitor.call("/api/shared/does-not-exist")
    check("不存在的分享返回 404", status == 404, status)

    print("\n[6] 未登录访问接口")
    status, _ = visitor.call("/api/events")
    check("未登录读事件被拒", status == 401, status)
    status, _ = visitor.call("/api/assets")
    check("未登录读媒体被拒", status == 401, status)

    print("\n%d 项通过，%d 项失败" % (PASS, len(FAIL)))
    if FAIL:
        print("失败项:", ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
