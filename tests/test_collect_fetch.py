"""collect.py 的上游路径：parse_date、sanitize、fetch 的重试/gzip/HTML 与运行内去重。

背景（2026-12-30 评审 P1）：fetch() 整个主路径 0 覆盖——429/5xx 退避重试、
gzip 解压、HTML 页识别、异常分支；parse_date 的时区回退与 ISO 回退也没有用例。
"""
import contextlib
import gzip
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import collect  # noqa: E402
import store  # noqa: E402

SRC = {"id": "test-src", "name": "Test", "url": "https://example.org/feed",
       "region": "global", "category": "macro", "weight": 1.0}

RSS = (b'<?xml version="1.0" encoding="UTF-8"?>'
       b"<rss><channel><item><title>Item one</title>"
       b"<link>https://example.org/a</link>"
       b"<description>Summary text</description>"
       b"<pubDate>Fri, 20 Nov 2026 12:00:00 +0000</pubDate></item>"
       b"</channel></rss>")


class _Resp:
    def __init__(self, body):
        self._body = body

    def read(self, amt=None):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code, msg="err"):
    return urllib.error.HTTPError("https://example.org/feed", code, msg, {}, io.BytesIO(b""))


class ParseDateTest(unittest.TestCase):
    def test_empty_returns_none(self):
        self.assertIsNone(collect.parse_date(""))
        self.assertIsNone(collect.parse_date(None))

    def test_naive_datetime_gets_utc(self):
        self.assertEqual(collect.parse_date("2026-12-01 08:30:00"), "2026-12-01T08:30:00Z")

    def test_iso_with_offset_is_converted_to_utc(self):
        self.assertEqual(collect.parse_date("2026-12-01T08:00:00+08:00"),
                         "2026-12-01T00:00:00Z")

    def test_iso_fallback_handles_fractional_seconds(self):
        # 不带秒的小数位 / 纯 ISO 串：strptime 的格式表都不匹配，走 fromisoformat 回退
        self.assertEqual(collect.parse_date("2026-12-01T08:00:00.500000+00:00"),
                         "2026-12-01T08:00:00Z")

    def test_iso_fallback_naive_is_treated_as_utc(self):
        self.assertEqual(collect.parse_date("2026-12-01T08:00:00"), "2026-12-01T08:00:00Z")

    def test_unparseable_returns_none(self):
        self.assertIsNone(collect.parse_date("not a date"))


class SanitizeTest(unittest.TestCase):
    def test_unknown_entity_is_dropped(self):
        self.assertEqual(collect.sanitize(b"a &nosuchentity; b"), b"a  b")

    def test_html_entity_becomes_numeric_reference(self):
        self.assertEqual(collect.sanitize(b"a&nbsp;b"), b"a&#160;b")

    def test_xml_builtin_entity_is_left_alone(self):
        self.assertEqual(collect.sanitize(b"a&amp;b"), b"a&amp;b")


class CleanAndFeedTest(unittest.TestCase):
    def test_clean_empty_text(self):
        self.assertEqual(collect.clean(""), "")
        self.assertEqual(collect.clean(None), "")

    def test_item_without_title_is_skipped(self):
        xml = (b"<rss><channel><item><link>https://example.org/no-title</link></item>"
               b"<item><title>Kept</title><link>https://example.org/kept</link></item>"
               b"</channel></rss>")
        items = collect.parse_feed(xml, SRC)
        self.assertEqual([i["title"] for i in items], ["Kept"])


class FetchTest(unittest.TestCase):
    def test_success_parses_feed(self):
        with mock.patch("urllib.request.urlopen", return_value=_Resp(RSS)) as m:
            sid, ok, n, secs, items, err = collect.fetch(SRC, 5)
        self.assertEqual((sid, ok, n, err), ("test-src", True, 1, ""))
        self.assertEqual(items[0]["title"], "Item one")
        self.assertEqual(m.call_count, 1)

    def test_gzip_payload_is_decompressed(self):
        body = gzip.compress(RSS)
        with mock.patch("urllib.request.urlopen", return_value=_Resp(body)):
            sid, ok, n, secs, items, err = collect.fetch(SRC, 5)
        self.assertTrue(ok)
        self.assertEqual(n, 1)

    def test_html_page_is_not_a_feed(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=_Resp(b"<!DOCTYPE html><html>...</html>")):
            sid, ok, n, secs, items, err = collect.fetch(SRC, 5)
        self.assertFalse(ok)
        self.assertIn("not a feed", err)

    def test_429_is_retried_then_succeeds(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            if len(calls) == 1:
                raise _http_error(429, "Too Many Requests")
            return _Resp(RSS)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                mock.patch("time.sleep") as sleep, \
                mock.patch("random.uniform", return_value=0.0):
            sid, ok, n, secs, items, err = collect.fetch(SRC, 5)
        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleep.call_count, 1)

    def test_404_is_not_retried(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            raise _http_error(404, "Not Found")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            sid, ok, n, secs, items, err = collect.fetch(SRC, 5)
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)
        self.assertIn("404", err)

    def test_retries_exhausted_reports_last_error(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            raise _http_error(503, "Unavailable")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                mock.patch("time.sleep"), mock.patch("random.uniform", return_value=0.0):
            sid, ok, n, secs, items, err = collect.fetch(SRC, 5, attempts=3)
        self.assertFalse(ok)
        self.assertEqual(len(calls), 3)
        self.assertIn("503", err)

    def test_unexpected_error_is_not_retried(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            raise OSError("connection reset")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            sid, ok, n, secs, items, err = collect.fetch(SRC, 5)
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)
        self.assertIn("OSError", err)


class CollectMainDedupeTest(unittest.TestCase):
    def test_duplicate_item_ids_are_kept_once(self):
        item = {"id": "same-id", "source": "a", "region": "global", "category": "macro",
                "title": "t", "link": "https://example.org/x", "summary": "s",
                "published": "2026-11-23T00:00:00Z", "weight": 1.0}

        def fake_fetch(source, timeout):
            return source["id"], True, 1, 0.1, [dict(item)], ""

        sources = [dict(SRC, id="a"), dict(SRC, id="b")]
        seen = {}

        def fake_upsert(items):
            seen["items"] = items
            return len(items)

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sources.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"sources": sources}, f)
            buf = io.StringIO()
            with mock.patch.object(collect, "HERE", d), \
                    mock.patch.object(collect, "fetch", side_effect=fake_fetch), \
                    mock.patch.object(store, "upsert_many", side_effect=fake_upsert), \
                    contextlib.redirect_stdout(buf):
                rc = collect.main(["--sources", path])
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen["items"]), 1)
        self.assertIn("1 fetched", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
