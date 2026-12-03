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
SINGLE = {
    "title": "翻院墙被罚站",
    "category": "friendship",
    "event_date": "2008-07-15",
    "end_date": "",
    "emotion": "joy",
    "place_name": "学校后墙",
    "summary": "和陈默翻院墙，被班主任罚站。",
    "insight": "有些朋友是一起挨罚认识的。",
}
JSON_BODY = json.dumps({"choices": [{"message": {"content": json.dumps(
    {"kind": "event", "items": [SINGLE]}, ensure_ascii=False)}}]})
CONFIG.write(json.dumps({"database_dsn": "unused", "ai": {"provider": "openai", "base_url": "http://127.0.0.1:0", "model": "test", "api_key": "test-key", "timeout": 5}}))
CONFIG.close()
os.environ["BYGONE_CONFIG"] = CONFIG.name

from backend import ai  # noqa: E402


class FakeModel(http.server.BaseHTTPRequestHandler):
    status = 200
    body = JSON_BODY

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if FakeModel.status != 200:
            self.send_response(FakeModel.status)
            self.end_headers()
            self.wfile.write(b'{"error": "boom"}')
            return
        payload = FakeModel.body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


def first(draft):
    return draft["items"][0]


class LocalEngineTests(unittest.TestCase):
    def test_full_sentence(self):
        draft = ai.parse_local(
            "2008年7月15日，我和陈默在学校后墙翻出去，被班主任罚站，那天特别开心。后来才明白，有些朋友是一起挨罚认识的。",
            [{"id": 7, "name": "陈默"}],
        )
        item = first(draft)
        self.assertEqual(draft["kind"], "event")
        self.assertEqual(item["event_date"], "2008-07-15")
        self.assertEqual(item["category"], "friendship")
        self.assertEqual(item["emotion"], "joy")
        self.assertEqual(item["person_ids"], [7])
        self.assertEqual(item["person_names"], ["陈默"])
        self.assertIn("一起挨罚", item["insight"] or "")
        self.assertEqual(draft["engine"], "local")

    def test_month_only_is_flagged(self):
        draft = ai.parse_local("2013年9月我去上大学了")
        self.assertEqual(first(draft)["event_date"], "2013-09-01")
        self.assertEqual(first(draft)["category"], "university")
        self.assertTrue(any("只精确到" in note for note in draft["notes"]))

    def test_season_maps_to_a_month(self):
        draft = ai.parse_local("2015年夏天在老家学会了游泳")
        self.assertEqual(first(draft)["event_date"][5:7], "07")

    def test_missing_date_is_flagged(self):
        draft = ai.parse_local("和爸妈吵架，很难过")
        self.assertIsNone(first(draft)["event_date"])
        self.assertEqual(first(draft)["emotion"], "sorrow")
        self.assertTrue(any("没有识别到日期" in note for note in draft["notes"]))
        self.assertIsNone(first(draft)["place_name"])

    def test_place_extraction(self):
        draft = ai.parse_local("2001年我在杭州市西湖区读书")
        self.assertEqual(first(draft)["place_name"], "杭州市西湖区")

    def test_title_falls_back_to_category(self):
        draft = ai.parse_local("那是一段很长很长的日子，长得说不清楚，也没有什么特别的事情发生。")
        self.assertTrue(draft["items"][0]["title"])
        self.assertLessEqual(len(draft["items"][0]["title"]), 24)

    def test_a_range_becomes_one_period(self):
        draft = ai.parse_local("2010 年到 2014 年我在南京读大学")
        self.assertEqual(draft["kind"], "period")
        self.assertEqual(len(draft["items"]), 1)
        item = first(draft)
        self.assertEqual(item["kind"], "period")
        self.assertEqual(item["event_date"], "2010-01-01")
        self.assertEqual(item["end_date"], "2014-01-01")
        self.assertEqual(item["title"], "我在南京读大学")

    def test_precise_range_keeps_both_dates(self):
        draft = ai.parse_local("2010年9月1日到2014年6月30日在南京大学读书")
        item = first(draft)
        self.assertEqual(item["event_date"], "2010-09-01")
        self.assertEqual(item["end_date"], "2014-06-30")
        self.assertEqual(item["title"], "在南京大学读书")

    def test_two_time_points_become_two_events(self):
        draft = ai.parse_local("2010年入学，2014年毕业")
        self.assertEqual(draft["kind"], "multiple")
        self.assertEqual(len(draft["items"]), 2)
        titles = [item["title"] for item in draft["items"]]
        self.assertEqual(titles, ["入学", "毕业"])
        self.assertEqual([item["event_date"] for item in draft["items"]], ["2010-01-01", "2014-01-01"])

    def test_two_sentences_become_two_events(self):
        draft = ai.parse_local("2008年地震。2010年搬家。")
        self.assertEqual(draft["kind"], "multiple")
        self.assertEqual(len(draft["items"]), 2)
        self.assertEqual(first(draft)["summary"], "2008年地震")

    def test_one_date_stays_one_event(self):
        draft = ai.parse_local("2015年夏天，我在云南支教了两个月")
        self.assertEqual(draft["kind"], "event")
        self.assertEqual(len(draft["items"]), 1)


class AiEngineTests(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        port = self.server.server_address[1]
        self._patch_base_url("http://127.0.0.1:%d/v1" % port)
        FakeModel.status = 200
        FakeModel.body = JSON_BODY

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
        self.assertEqual(draft["kind"], "event")
        item = first(draft)
        self.assertEqual(item["title"], "翻院墙被罚站")
        self.assertEqual(item["event_date"], "2008-07-15")
        self.assertEqual(item["place_name"], "学校后墙")
        self.assertEqual(item["person_ids"], [1])

    def test_ai_can_split_one_sentence_into_two(self):
        FakeModel.body = json.dumps({"choices": [{"message": {"content": json.dumps({
            "kind": "multiple",
            "items": [
                {"title": "入学", "kind": "event", "category": "school", "event_date": "2010-09-01", "end_date": ""},
                {"title": "毕业", "kind": "event", "category": "school", "event_date": "2014-06-30", "end_date": ""},
            ],
        }, ensure_ascii=False)}}]})
        draft = ai.draft_event("2010年9月入学，2014年6月毕业", [])
        self.assertEqual(draft["kind"], "multiple")
        self.assertEqual([item["title"] for item in draft["items"]], ["入学", "毕业"])
        self.assertEqual([item["event_date"] for item in draft["items"]], ["2010-09-01", "2014-06-30"])

    def test_ai_can_mark_a_period(self):
        FakeModel.body = json.dumps({"choices": [{"message": {"content": json.dumps({
            "kind": "period",
            "items": [{"title": "南京读大学", "kind": "period", "category": "university",
                       "event_date": "2010-09-01", "end_date": "2014-06-30", "summary": "在南京读大学"}],
        }, ensure_ascii=False)}}]})
        draft = ai.draft_event("2010年9月到2014年6月在南京读大学", [])
        self.assertEqual(draft["kind"], "period")
        item = first(draft)
        self.assertEqual(item["end_date"], "2014-06-30")
        self.assertEqual(item["kind"], "period")

    def test_ai_failure_falls_back_to_local(self):
        FakeModel.status = 500
        draft = ai.draft_event("2008年夏天在院子里和发小一起玩耍，很开心", [])
        self.assertEqual(draft["engine"], "local-fallback")
        self.assertEqual(first(draft)["category"], "friendship")
        self.assertTrue(any("AI" in note for note in draft["notes"]))


if __name__ == "__main__":
    import atexit

    atexit.register(lambda: os.path.exists(CONFIG.name) and os.unlink(CONFIG.name))
    unittest.main(verbosity=2)
