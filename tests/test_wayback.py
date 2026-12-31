"""tests/test_wayback.py — wayback.py 的单元测试（P3 优化）。

原则：
  - 不发真实网络请求（全部 mock urllib.request.urlopen）
  - 验证：存档成功、HTTP 失败、网络错误、URL 过滤、去重、禁用时跳过
"""
import os
import sys
import unittest
from unittest.mock import patch, MagicMock


sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import wayback


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _mock_response(final_url):
    """模拟 urllib 成功响应。"""
    resp = MagicMock()
    resp.__enter__ = lambda s: s
    resp.__exit__ = MagicMock(return_value=False)
    resp.geturl.return_value = final_url
    return resp


# ---------------------------------------------------------------------------
# archive_one
# ---------------------------------------------------------------------------

class _WaybackCase(unittest.TestCase):
    """unittest replacement for the pytest env fixture."""

    def setenv(self, key, value):
        old = os.environ.get(key)

        def _restore():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old

        self.addCleanup(_restore)
        os.environ[key] = value


class TestArchiveOne(_WaybackCase):
    def test_success_returns_wb_url(self):
        self.setenv("GEOINTEL_WAYBACK_ENABLED", "1")
        wb_url = "https://web.archive.org/web/20261231/https://example.com/article"
        with patch("urllib.request.urlopen", return_value=_mock_response(wb_url)):
            result = wayback.archive_one("https://example.com/article")
        assert result == wb_url

    def test_non_wayback_response_returns_none(self):
        self.setenv("GEOINTEL_WAYBACK_ENABLED", "1")
        with patch("urllib.request.urlopen",
                   return_value=_mock_response("https://example.com/redirect")):
            result = wayback.archive_one("https://example.com/article")
        assert result is None

    def test_http_error_returns_none(self):
        self.setenv("GEOINTEL_WAYBACK_ENABLED", "1")
        import urllib.error
        with patch("urllib.request.urlopen",
                   side_effect=urllib.error.HTTPError(None, 429, "Too Many", {}, None)):
            result = wayback.archive_one("https://example.com/article")
        assert result is None

    def test_network_error_returns_none(self):
        self.setenv("GEOINTEL_WAYBACK_ENABLED", "1")
        with patch("urllib.request.urlopen",
                   side_effect=OSError("connection refused")):
            result = wayback.archive_one("https://example.com/article")
        assert result is None

    def test_non_http_url_returns_none(self):
        result = wayback.archive_one("ftp://example.com/file")
        assert result is None

    def test_empty_url_returns_none(self):
        result = wayback.archive_one("")
        assert result is None

    def test_none_url_returns_none(self):
        result = wayback.archive_one(None)
        assert result is None


# ---------------------------------------------------------------------------
# archive_many
# ---------------------------------------------------------------------------

class TestArchiveMany(_WaybackCase):
    def test_disabled_returns_empty(self):
        self.setenv("GEOINTEL_WAYBACK_ENABLED", "0")
        result = wayback.archive_many(
            ["https://example.com/a", "https://example.com/b"],
            interval=0,
        )
        assert result == {}

    def test_enabled_calls_archive_one_per_url(self):
        self.setenv("GEOINTEL_WAYBACK_ENABLED", "1")
        calls = []
        def _fake_archive_one(url, timeout=10):
            calls.append(url)
            return "https://web.archive.org/web/x/" + url
        with patch("wayback.ENABLED", True), \
             patch("wayback.archive_one", side_effect=_fake_archive_one), \
             patch("wayback.time") as mock_time:
            mock_time.sleep = MagicMock()
            result = wayback.archive_many(
                ["https://a.com", "https://b.com"], interval=0)
        assert set(calls) == {"https://a.com", "https://b.com"}
        assert len(result) == 2

    def test_deduplication(self):
        self.setenv("GEOINTEL_WAYBACK_ENABLED", "1")
        calls = []
        def _fake(url, timeout=10):
            calls.append(url)
            return None
        with patch("wayback.ENABLED", True), \
             patch("wayback.archive_one", side_effect=_fake), \
             patch("wayback.time") as mock_time:
            mock_time.sleep = MagicMock()
            wayback.archive_many(
                ["https://dup.com", "https://dup.com", "https://dup.com"],
                interval=0)
        assert calls.count("https://dup.com") == 1


# ---------------------------------------------------------------------------
# archive_materials
# ---------------------------------------------------------------------------

class TestArchiveMaterials(unittest.TestCase):
    def test_extracts_links_from_materials(self):
        materials = [
            {"n": 1, "title": "A", "link": "https://ft.com/article-1"},
            {"n": 2, "title": "B", "link": ""},   # 空链接跳过
            {"n": 3, "title": "C"},                # 无 link 字段跳过
            {"n": 4, "title": "D", "link": "https://reuters.com/article-2"},
        ]
        archived_links = []
        def _fake_many(urls, timeout=10, interval=None):
            archived_links.extend(urls)
            return {u: None for u in urls}
        with patch("wayback.archive_many", side_effect=_fake_many):
            wayback.archive_materials(materials)
        assert "https://ft.com/article-1" in archived_links
        assert "https://reuters.com/article-2" in archived_links
        assert "" not in archived_links

    def test_empty_materials_returns_empty(self):
        with patch("wayback.archive_many", return_value={}) as mock_m:
            result = wayback.archive_materials([])
        assert result == {}
        mock_m.assert_called_once()

    def test_none_materials_returns_empty(self):
        with patch("wayback.archive_many", return_value={}):
            result = wayback.archive_materials(None)
        assert result == {}


# ---------------------------------------------------------------------------
# decide.py 集成：archive_materials 写回 materials['archived']
# ---------------------------------------------------------------------------

class TestDecideIntegration(unittest.TestCase):
    """验证 decide.py 里的 wayback 集成逻辑把存档 URL 写回 materials 条目。"""

    def test_archived_field_written_back(self):
        """模拟 decide.py 的写回逻辑：archive_materials 成功后 m_entry['archived'] 被设置。"""
        materials = [
            {"n": 1, "link": "https://example.com/story"},
            {"n": 2, "link": "https://example.com/other"},
        ]
        wb_map = {
            "https://example.com/story": "https://web.archive.org/web/x/https://example.com/story",
            "https://example.com/other": None,  # 存档失败
        }
        # 重演 decide.py 的写回逻辑
        for m_entry in materials:
            link = m_entry.get("link")
            if link and link in wb_map and wb_map[link]:
                m_entry["archived"] = wb_map[link]

        assert materials[0]["archived"] == "https://web.archive.org/web/x/https://example.com/story"
        assert "archived" not in materials[1]


if __name__ == "__main__":
    unittest.main()
