"""Checks for the sentence-to-draft parser.

Runs offline: the local engine needs no network, and the AI path is exercised
against a throwaway HTTP server that imitates an OpenAI-compatible endpoint.

    ./bin/python tests/test_ai_parse.py
"""

import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CONFIG = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
JSON_BODY = json.dumps({"choices": [{"message": {"content": json.dumps({
    "title": "翻院墙被罚站",
    "category": "friendship",
    "event_date": "2008-07-15",
    "end_date": "",
    "emotion": "joy",
    "place_name": "学校后墙",
    "summary": "和陈默翻院墙，被班主任罚站。",
    "insight": "有些朋友是一起挨罚认识的。",
}, ensure_ascii=False)}}]})
CONFIG.write(json.dumps({"database_dsn": "unused", "ai": {"provider": "openai", "base_url": "http://127.0.0.1:0", "model": "test", "timeout": 5}}))
CONFIG.close()
os.environ["BYGONE_CONFIG"] = CONFIG.name
os.environ["BYGONE_AI_API_KEY"] = "test-key"

from backend import ai  # noqa: E402


class FakeModel(http.server.BaseHTTPRequestHandler):
    status = 200

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if FakeModel.status != 200:
            self.send_response(FakeModel.status)
            self.end_headers()
            self.wfile.write(b'{"error": "boom"}')
            return
        body = JSON_BODY.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class LocalEngineTests(unittest.TestCase):
    def test_full_sentence(self):
        draft = ai.parse_local(
            "2008年7月15日，我和陈默在学校后墙翻出去，被班主任罚站，那天特别开心。后来才明白，有些朋友是一起挨罚认识的。",
            [{"id": 7, "name": "陈默"}],
        )
        self.assertEqual(draft["event_date"], "2008-07-15")
        self.assertEqual(draft["category"], "friendship")
        self.assertEqual(draft["emotion"], "joy")
        self.assertEqual(draft["person_ids"], [7])
        self.assertEqual(draft["person_names"], ["陈默"])
        self.assertIn("一起挨罚", draft["insight"] or "")
        self.assertEqual(draft["engine"], "local")

    def test_month_only_is_flagged(self):
        draft = ai.parse_local("2013年9月我去上大学了")
        self.assertEqual(draft["event_date"], "2013-09-01")
        self.assertEqual(draft["category"], "university")
        self.assertTrue(any("只精确到" in note for note in draft["notes"]))

    def test_season_maps_to_a_month(self):
        draft = ai.parse_local("2015年夏天在老家学会了游泳")
        self.assertEqual(draft["event_date"][5:7], "07")

    def test_missing_date_is_flagged(self):
        draft = ai.parse_local("和爸妈吵架，很难过")
        self.assertIsNone(draft["event_date"])
        self.assertEqual(draft["emotion"], "sorrow")
        self.assertTrue(any("没有识别到日期" in note for note in draft["notes"]))
        self.assertIsNone(draft["place_name"])

    def test_place_extraction(self):
        draft = ai.parse_local("2001年我在杭州市西湖区读书")
        self.assertEqual(draft["place_name"], "杭州市西湖区")

    def test_title_falls_back_to_category(self):
        draft = ai.parse_local("那是一段很长很长的日子，长得说不清楚，也没有什么特别的事情发生。")
        self.assertTrue(draft["title"])
        self.assertLessEqual(len(draft["title"]), 24)


class AiEngineTests(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        port = self.server.server_address[1]
        self._patch_base_url("http://127.0.0.1:%d/v1" % port)
        FakeModel.status = 200

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def _patch_base_url(self, url):
        with open(CONFIG.name, "r", encoding="utf-8") as handle:
            config = json.load(handle)
        config["ai"]["base_url"] = url
        with open(CONFIG.name, "w", encoding="utf-8") as handle:
            json.dump(config, handle)

    def test_ai_refines_the_draft(self):
        draft = ai.draft_event("2008年夏天和陈默翻院墙被罚站", [{"id": 1, "name": "陈默"}])
        self.assertEqual(draft["engine"], "ai")
        self.assertEqual(draft["title"], "翻院墙被罚站")
        self.assertEqual(draft["event_date"], "2008-07-15")
        self.assertEqual(draft["place_name"], "学校后墙")

    def test_ai_failure_falls_back_to_local(self):
        FakeModel.status = 500
        draft = ai.draft_event("2008年夏天在院子里和发小一起玩耍，很开心", [])
        self.assertEqual(draft["engine"], "local-fallback")
        self.assertEqual(draft["category"], "friendship")
        self.assertTrue(any("AI" in note for note in draft["notes"]))


if __name__ == "__main__":
    import atexit

    atexit.register(lambda: os.path.exists(CONFIG.name) and os.unlink(CONFIG.name))
    unittest.main(verbosity=2)
