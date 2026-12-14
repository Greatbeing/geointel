"""采集层的容错与配置校验。

回归用例：
1. 发布日期解析失败曾被当成「今天」——几个月前的旧闻会顶到简报最前面。
2. sources.json 里源名重复时，两个源共用一条采集水位（ETag/失败计数），
   其中一个从此静默不再更新。
"""

from __future__ import annotations

import pytest

from geointel.collectors.rss import _entry_published, load_sources
from geointel.core.utils import parse_date, parse_date_opt


class TestStrictDateParsing:
    def test_parse_date_opt_returns_none_on_garbage(self):
        assert parse_date_opt("garbage") is None
        assert parse_date_opt("昨天") is None
        assert parse_date_opt("") is None
        assert parse_date_opt(None) is None

    def test_parse_date_opt_parses_real_formats(self):
        assert parse_date_opt("2026-12-13").strftime("%Y-%m-%d") == "2026-12-13"
        assert parse_date_opt("2026-12-13T10:00:00Z").day == 13
        assert parse_date_opt("Sat, 13 Dec 2026 10:00:00 GMT").day == 13

    def test_lenient_parse_date_still_falls_back(self):
        # 宽松版本保持原语义（渲染等场景需要「总有个值」），改的是严格版本
        assert parse_date("garbage") is not None


class TestEntryPublished:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Sat, 13 Dec 2026 10:00:00 GMT", "2026-12-13T10:00:00Z"),
            ("2026-12-13T10:00:00Z", "2026-12-13T10:00:00Z"),
            ("2026-12-13", "2026-12-13T00:00:00Z"),
            ("13 Dec 2026", "2026-12-13T00:00:00Z"),
            ("2026年12月13日", "2026-12-13T00:00:00Z"),
        ],
    )
    def test_known_formats(self, raw, expected):
        assert _entry_published(raw) == expected

    @pytest.mark.parametrize("raw", ["garbage", "昨天", "", "   "])
    def test_unparseable_is_blank_not_today(self, raw):
        assert _entry_published(raw) == ""


class TestSourceNameUniqueness:
    def test_duplicate_name_rejected(self, tmp_path):
        cfg = tmp_path / "sources.json"
        cfg.write_text(
            '[{"name":"AMRO","url":"https://a.test/feed"},'
            ' {"name":"AMRO","url":"https://b.test/feed"}]',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="重复"):
            load_sources(str(cfg))

    def test_same_name_same_url_is_fine(self, tmp_path):
        cfg = tmp_path / "sources.json"
        cfg.write_text(
            '[{"name":"AMRO","url":"https://a.test/feed"},'
            ' {"name":"AMRO","url":"https://a.test/feed"}]',
            encoding="utf-8",
        )
        assert len(load_sources(str(cfg))) == 2

    def test_missing_name_defaults_to_hostname(self, tmp_path):
        cfg = tmp_path / "sources.json"
        cfg.write_text('[{"url":"https://example.test/feed"}]', encoding="utf-8")
        assert load_sources(str(cfg))[0].name == "example.test"
