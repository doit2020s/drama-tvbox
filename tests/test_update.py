import datetime as dt
import unittest
from unittest.mock import patch
from scripts import update as u


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.s = dict(api="https://example.org/", key="one", name="测试",
                      section="AI真人剧", category="AI漫剧", keyword="AI真人")
        self.now = dt.datetime.now(dt.timezone.utc)

    def generate(self, passed, old=None, hours=0):
        checks = [dict(key="one", passed=passed, tested=3, section="AI真人剧")]
        return u.build([self.s], checks, old or {}, self.now + dt.timedelta(hours=hours))

    def test_gate_and_cache(self):
        self.assertFalse(self.generate(1)[0]["sites"])
        data, old = self.generate(2)
        self.assertEqual(old["verified"], 1)
        self.assertIn("wd=", data["sites"][0]["api"])
        self.assertEqual(data["sites"][0]["searchable"], 0)
        new, status = self.generate(0, old, 48)
        self.assertIn("待复检", new["sites"][0]["name"])
        self.assertEqual(status["verified"], 0)
        self.assertEqual(status["cached"], 1)
        self.assertFalse(self.generate(0, status, 73)[0]["sites"])
        self.s["api"] = "https://new.example.org/"
        self.assertFalse(self.generate(0, old, 12)[0]["sites"])

    @patch.object(u, "fetch")
    def test_nested_playlist(self, fetch):
        fetch.side_effect = [
            ("https://example.org/a", b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=10\nb/list.m3u8"),
            ("https://example.org/b/list.m3u8", b"#EXTM3U\n#EXTINF:4,\npart.ts")]
        self.assertEqual(u.playlist("https://example.org/a"), "https://example.org/b/part.ts")

    def test_scope_home(self):
        source = dict(self.s)
        del source["keyword"]
        self.assertTrue(u.site_for(source, 52)["api"].endswith("?t=52"))

    def test_reject_html(self):
        with self.assertRaises(ValueError):
            u.decode(b"<html>blocked</html>" * 300)

    def test_reject_private(self):
        for address in ["http://example.org", "https://127.0.0.1/a",
                        "https://169.254.169.254/", "https://foo@localhost"]:
            with self.assertRaises(ValueError):
                u.target(address)

    @patch.object(u, "sample")
    @patch.object(u, "query")
    def test_keywords(self, query, sample):
        query.side_effect = [{"class": [{"type_id": 9, "type_name": "AI漫剧"}]},
                             {"class": [{"type_name": "AI漫剧"}], "list": [{"type_name": "AI漫剧"}]},
                             {"list": [{"type_name": "AI漫剧", "vod_id": 2, "vod_name": "普通剧"}]}]
        self.assertEqual(u.check(self.s)["passed"], 0)
        sample.assert_not_called()


if __name__ == "__main__":
    unittest.main()
