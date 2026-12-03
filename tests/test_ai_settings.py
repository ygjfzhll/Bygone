"""AI settings: the merge rules behind the settings sheet, and the probe call.

No database and no real network: a throwaway HTTP server imitates an
OpenAI-compatible endpoint, and a temp config file stands in for config.json.

    ./bin/python tests/test_ai_settings.py
"""

import http.server
import json
import os
import tempfile
import threading

CONFIG = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
CONFIG.write(json.dumps({
    "database_dsn": "unused",
    "ai": {
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key": "saved-key",
        "timeout": 30,
    },
}))
CONFIG.close()
os.environ["BYGONE_CONFIG"] = CONFIG.name

import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend import ai  # noqa: E402


class FakeModel(http.server.BaseHTTPRequestHandler):
    status = 200
    body = json.dumps({"choices": [{"message": {"content": "可用"}}]})
    last_request = None

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        FakeModel.last_request = json.loads(raw.decode("utf-8"))
        if FakeModel.status != 200:
            self.send_response(FakeModel.status)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        payload = FakeModel.body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


def serve():
    server = http.server.HTTPServer(("127.0.0.1", 0), FakeModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


server = serve()
BASE = "http://127.0.0.1:%d" % server.server_address[1]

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


def test_keeps_the_saved_key():
    merged = ai.merge_ai_config({"api_key": "saved-key"}, {"api_key": "", "model": "gpt-4o"})
    check("an empty key keeps the saved one", merged["api_key"] == "saved-key", merged)
    check("the model still changes", merged["model"] == "gpt-4o", merged)


def test_clear_removes_the_key():
    merged = ai.merge_ai_config({"api_key": "saved-key"}, {"api_key": "clear"})
    check("'clear' really removes the key", merged["api_key"] == "", merged)


def test_new_key_replaces():
    merged = ai.merge_ai_config({"api_key": "old"}, {"api_key": "  sk-new  "})
    check("a new key is trimmed and stored", merged["api_key"] == "sk-new", merged)


def test_timeout_bounds():
    for bad in (0, 600, "abc"):
        try:
            ai.merge_ai_config({}, {"timeout": bad})
        except ValueError:
            continue
        check("timeout %r is rejected" % bad, False)
        return
    check("timeouts outside 1..300 are rejected", True)
    merged = ai.merge_ai_config({}, {"timeout": "45"})
    check("a valid timeout is stored as a number", merged["timeout"] == 45.0, merged)


def test_unknown_fields_are_ignored():
    merged = ai.merge_ai_config({"api_key": "k"}, {"whatever": "x"})
    check("unknown fields do not leak in", "whatever" not in merged, merged)


def test_temperature_switch():
    check("default temperature is 0.2", ai.parse_temperature(None) == 0.2)
    check("'off' stops sending temperature", ai.parse_temperature("off") is None)
    check("numbers pass through", ai.parse_temperature("0.5") == 0.5)


def test_settings_use_the_preset():
    settings = ai.ai_settings()
    check("config wins over the preset", settings["base_url"] == "https://api.deepseek.com/v1", settings)
    check("the key is visible to the server", settings["api_key"] == "saved-key", settings)
    check("ai_ready is true with a key", ai.ai_ready() is True)


def test_probe_success():
    FakeModel.status = 200
    settings = dict(ai.ai_settings())
    settings["base_url"] = BASE
    result = ai.probe_connection(settings, timeout=5)
    check("a working endpoint reports ok", result["ok"] is True, result)
    check("the probe sends a tiny request", FakeModel.last_request["max_tokens"] == 16, FakeModel.last_request)
    check("the probe carries the model", FakeModel.last_request["model"] == "deepseek-chat")


def test_probe_failure():
    FakeModel.status = 401
    settings = dict(ai.ai_settings())
    settings["base_url"] = BASE
    try:
        ai.probe_connection(settings, timeout=5)
    except ValueError as exc:
        check("a rejected key is reported readably", "401" in str(exc), str(exc))
    else:
        check("a rejected key is reported readably", False)


def test_no_temperature_when_off():
    FakeModel.status = 200
    settings = dict(ai.ai_settings())
    settings["base_url"] = BASE
    settings["temperature"] = None
    ai.probe_connection(settings, timeout=5)
    check("temperature stays out of the body when off", "temperature" not in FakeModel.last_request, FakeModel.last_request)


test_keeps_the_saved_key()
test_clear_removes_the_key()
test_new_key_replaces()
test_timeout_bounds()
test_unknown_fields_are_ignored()
test_temperature_switch()
test_settings_use_the_preset()
test_probe_success()
test_probe_failure()
test_no_temperature_when_off()

server.shutdown()
os.unlink(CONFIG.name)

print()
if FAIL:
    print("%d passed, %d failed" % (PASS, len(FAIL)))
    sys.exit(1)
print("%d passed" % PASS)
