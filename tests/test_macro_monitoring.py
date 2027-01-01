"""Offline tests for 10+3 indicator collection, evidence reports and Pages rendering."""
import os
import re
import json
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
sys.path.insert(0, ROOT)

import macro_collect
import macro_weekly_report
import render
from render.macro import _macro_country_coverage_panel, _macro_indicator_panel, _macro_weekly_panel  # noqa: E402


def wb_payload(code, value=1.25, year="2024"):
    return [{"page": 1}, [{"country": {"id": code}, "date": year, "value": value}]]


class MacroCollectorTest(unittest.TestCase):
    def test_hong_kong_is_a_distinct_economy_with_official_news_source(self):
        self.assertEqual(len(macro_collect.COUNTRIES), 14)
        self.assertEqual(macro_collect.COUNTRIES["CN"]["name"], "中国内地")
        self.assertEqual(macro_collect.COUNTRIES["HK"]["name"], "中国香港")
        parsed = macro_collect.parse_payload(wb_payload("HK", value=2.4))
        self.assertIn("HK", parsed)
        with open(os.path.join(ROOT, "sources.json"), encoding="utf-8") as f:
            sources = json.load(f)["sources"]
        hk_sources = [source for source in sources if source.get("id") == "gn-hk-official"]
        self.assertEqual(len(hk_sources), 1)
        self.assertEqual(hk_sources[0]["region"], "hk")
        self.assertIn("site:hkma.gov.hk", hk_sources[0]["url"])
        self.assertIn("site:censtatd.gov.hk", hk_sources[0]["url"])

    def test_parse_payload_keeps_zero_and_rejects_invalid_rows(self):
        payload = [{"page": 1}, [
            {"country": {"id": "ID"}, "date": "2024", "value": 0},
            {"country": {"id": "US"}, "date": "2024", "value": 2},
            {"country": {"id": "TH"}, "date": "2024", "value": None},
            {"country": {"id": "JP"}, "date": "bad", "value": 4},
            {"country": {"id": "KR"}, "date": "2024", "value": float("nan")},
        ]]
        self.assertEqual(macro_collect.parse_payload(payload), {"ID": [{"year": 2024, "value": 0.0}]})

    def test_aggregate_failure_falls_back_to_country_queries(self):
        seen = []

        def fake_fetch(url):
            seen.append(url)
            path = url.split("/country/", 1)[1].split("/indicator/", 1)[0]
            if ";" in path:
                raise TimeoutError("aggregate query timed out")
            return wb_payload(path, value=2.0)

        rows, status = macro_collect.fetch_indicator(
            "gdp_growth", macro_collect.INDICATORS["gdp_growth"], 2024, 2024, fake_fetch)
        self.assertEqual(set(rows), set(macro_collect.COUNTRIES))
        self.assertEqual(status["status"], "ok")
        self.assertEqual(len(seen), 15)

    def test_partial_aggregate_falls_back_only_for_missing_countries(self):
        seen = []

        def fake_fetch(url):
            path = url.split("/country/", 1)[1].split("/indicator/", 1)[0]
            seen.append(path)
            if ";" in path:
                return wb_payload("ID", value=3.0)
            if path == "JP":
                raise TimeoutError("country query timed out")
            return wb_payload(path, value=2.0)

        rows, status = macro_collect.fetch_indicator(
            "gdp_growth", macro_collect.INDICATORS["gdp_growth"], 2024, 2024, fake_fetch)
        self.assertEqual(len(rows), 13)
        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["failed_countries"], ["JP"])
        self.assertEqual(len(seen), 14)  # 13 10+3 members plus Hong Kong SAR as a separate economy
        snapshot = macro_collect.build_snapshot(
            {"gdp_growth": rows}, {"gdp_growth": status}, retrieved_at="2026-12-10T00:00:00Z")
        self.assertEqual(snapshot["countries"]["JP"]["indicators"]["gdp_growth"]["status"], "unavailable")

    def test_snapshot_keeps_old_values_as_stale_and_has_all_members_plus_hk(self):
        previous = {"countries": {"ID": {"name": "印度尼西亚", "indicators": {
            "inflation": {"observations": [{"year": 2023, "value": 3.2}],
                          "retrieved_at": "2026-01-01T00:00:00Z"}}}}}
        fetched = {"gdp_growth": {"ID": [{"year": 2024, "value": 5.1}]}}
        statuses = {key: {"status": "ok"} for key in macro_collect.INDICATORS}
        statuses["inflation"] = {"status": "failed", "error": "offline"}
        snapshot = macro_collect.build_snapshot(
            fetched, statuses, previous, retrieved_at="2026-12-10T00:00:00Z")
        self.assertEqual(len(snapshot["countries"]), 14)
        metrics = snapshot["countries"]["ID"]["indicators"]
        self.assertEqual(metrics["gdp_growth"]["status"], "current")
        self.assertEqual(metrics["inflation"]["status"], "stale")
        self.assertEqual(metrics["inflation"]["observations"][0]["year"], 2023)
        self.assertEqual(metrics["government_debt"]["status"], "no-data")
        self.assertEqual(snapshot["refresh"]["status"], "partial")

    def test_snapshot_persists_annual_frequency_and_chinese_definition(self):
        statuses = {key: {"status": "ok"} for key in macro_collect.INDICATORS}
        snapshot = macro_collect.build_snapshot(
            {"gdp_growth": {"ID": [{"year": 2024, "value": 5.1}]}}, statuses,
            retrieved_at="2026-12-10T00:00:00Z")
        self.assertEqual(snapshot["indicators"]["gdp_growth"]["frequency"], "年度")
        row = snapshot["countries"]["ID"]["indicators"]["gdp_growth"]
        self.assertIn("上一年", row["definition_zh"])
        self.assertEqual(row["frequency"], "年度")
        # 口径统一：只写 10+3（13 成员 + 单列中国香港），不得出现「14 国/14 个经济体」
        self.assertIn("10+3", snapshot["scope"])
        self.assertIn("13 个成员", snapshot["scope"])
        self.assertNotIn("14 个经济体", snapshot["scope"])

    def test_year_range_rejects_invalid_order(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                macro_collect.collect_snapshot(os.path.join(directory, "data.json"), 2025, 2024,
                                               fetcher=lambda _url: [])


class WeeklyReportEvidenceTest(unittest.TestCase):
    def test_data_evidence_ignores_bad_years_and_values(self):
        snapshot = {"countries": {"ID": {"name": "印度尼西亚", "indicators": {
            "gdp_growth": {"label": "GDP 增速", "code": "NY.GDP.MKTP.KD.ZG", "unit": "%",
                            "status": "current", "observations": [
                                {"year": "2023", "value": 5.0},
                                {"year": "bad", "value": 9.0},
                                {"year": 2024, "value": float("inf")}]}}}}}
        evidence = macro_weekly_report.build_data_evidence(snapshot)
        self.assertEqual(len(evidence), len(macro_weekly_report.REPORT_INDICATORS))
        self.assertEqual(evidence[0]["year"], 2023)
        self.assertEqual(evidence[0]["value"], 5.0)
        self.assertTrue(all(row["value"] is None for row in evidence[1:]))

    def test_missing_snapshot_is_explicit_evidence_not_zero(self):
        evidence = macro_weekly_report.build_data_evidence({})
        self.assertEqual(len(evidence), 1)
        self.assertIsNone(evidence[0]["value"])
        self.assertEqual(evidence[0]["status"], "snapshot-missing")
        self.assertIn("快照不存在", macro_weekly_report._evidence_text(evidence))

    def test_weekly_packet_has_traceable_news_and_data_ids(self):
        day = date(2026, 12, 10)
        items = [{"category": "official", "region": "id",
                  "title": "Indonesia inflation slows in November",
                  "summary": "Consumer price inflation falls.",
                  "published": "2026-12-09T00:00:00Z", "source": "source-id",
                  "link": "https://example.org/inflation"}]
        snapshot = {"scope": "10+3: ASEAN 10 + China, Japan, Korea (13 members) plus Hong Kong SAR as a separate economy",
                    "countries": {"ID": {"name": "印度尼西亚", "indicators": {
                        "gdp_growth": {"label": "实际 GDP 增速", "code": "NY.GDP.MKTP.KD.ZG",
                                        "unit": "%", "status": "current",
                                        "observations": [{"year": 2024, "value": 5.0}],
                                        "source_url": "https://api.worldbank.org/v2/indicator/NY.GDP.MKTP.KD.ZG"}}}}}
        packet = macro_weekly_report.build_evidence_packet(items, snapshot, date(2026, 12, 4), day)
        self.assertEqual([row["id"] for row in packet[:2]], ["E1", "D1"])
        self.assertEqual(len(packet), 1 + len(macro_weekly_report.REPORT_INDICATORS))
        self.assertTrue(any(row["kind"] == "news" for row in packet))
        self.assertTrue(any(row["kind"] == "data" for row in packet))
        self.assertIn("2024", macro_weekly_report._evidence_text(packet))
        self.assertIn("指标记录缺失", macro_weekly_report._evidence_text(packet))

    def test_citation_gate_rejects_unknown_and_uncited_paragraphs(self):
        packet = [{"id": "E1", "kind": "news"}]
        macro_weekly_report.validate_citations("## 判断\n\n事实与分析 [E1]", packet)
        with self.assertRaisesRegex(ValueError, "不存在"):
            macro_weekly_report.validate_citations("事实 [E9]", packet)
        with self.assertRaisesRegex(ValueError, "未引用"):
            macro_weekly_report.validate_citations("## 判断\n\n事实 [E1]\n\n未引用的推断。", packet)

    def test_report_contains_scope_and_source_index(self):
        packet = [{"id": "D1", "kind": "data", "country": "日本", "indicator": "GDP 增速",
                   "value": 1.2, "unit": "%", "year": 2024, "code": "NY.GDP.MKTP.KD.ZG",
                   "status": "current", "url": "https://api.worldbank.org/v2/indicator/NY.GDP.MKTP.KD.ZG"}]
        start, end = date(2026, 12, 4), date(2026, 12, 10)
        report = macro_weekly_report.render_report(packet, "## 本周核心判断\n\n事实 [D1]", start, end)
        self.assertIn("10+3", report)
        self.assertIn("13 个成员", report)
        self.assertIn("[D1](https://api.worldbank.org", report)
        self.assertIn("不代表 AMRO 官方观点", report)


class MacroRenderingTest(unittest.TestCase):
    def test_indicator_panel_marks_stale_and_displays_years(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "indicators.json")
            snapshot = {"countries": {"ID": {"name": "印度尼西亚", "indicators": {
                "gdp_growth": {"label": "实际 GDP 增速", "unit": "%", "code": "NY.GDP.MKTP.KD.ZG",
                                 "digits": 1, "status": "stale", "retrieved_at": "2026-01-01",
                                 "observations": [{"year": 2024, "value": 5.25}]}}}},
                "indicators": {"gdp_growth": {"label": "实际 GDP 增速", "unit": "%", "code": "NY.GDP.MKTP.KD.ZG"}},
                "refresh": {"status": "partial", "attempted_at": "2026-12-10T00:00:00Z"}}
            with open(path, "w", encoding="utf-8") as f:
                import json
                json.dump(snapshot, f, ensure_ascii=False)
            out = _macro_indicator_panel(path)
            self.assertIn("印度尼西亚", out)
            self.assertIn("2024†", out)
            self.assertIn("5.2", out)
            self.assertIn("年度序列不是实时数据", out)
            self.assertIn('role="region"', out)
            self.assertIn("沿用上次成功值", out)
            self.assertIn("World Bank Indicators API", out)

    def test_indicator_caliber_table_shows_definition_unit_and_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "indicators.json")
            snapshot = {
                "countries": {"ID": {"name": "印度尼西亚", "indicators": {
                    "gdp_growth": {"status": "current", "retrieved_at": "2026-12-10T12:02:03Z",
                                   "observations": [{"year": 2025, "value": 5.1}]}}}},
                "indicators": {},
                "refresh": {"status": "ok", "attempted_at": "2026-12-10T12:02:03Z"},
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, ensure_ascii=False)
            out = _macro_indicator_panel(path)
        # 口径表：指标定义、单位、覆盖、最新观测年都必须在页面上（实现细节不上页面）
        self.assertIn("年度实际国内生产总值相对上一年的百分比变化", out)
        self.assertIn("指标口径表", out)
        self.assertIn("<td>1/14</td>", out)          # 覆盖 1/14 个经济体
        self.assertIn("<td>2025</td>", out)          # 最新观测年
        self.assertIn("World Bank Indicators API", out)
        self.assertIn("2026-12-10 12:02:03 UTC", out)
        # 指标代码/API 链接不再铺在页面上，只留方法论入口
        self.assertNotIn("https://api.worldbank.org", out)
        self.assertIn("/methodology.html", out)

    def test_missing_indicator_snapshot_still_shows_metadata_and_missing_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "indicators.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"countries": {}, "indicators": {}, "refresh": {}}, f)
            out = _macro_indicator_panel(path)
        # 快照缺失时仍要给出可读的空态：口径表在、数据全为 —、注明数据源
        self.assertIn("0/14", out)
        self.assertIn("World Bank Indicators API", out)
        self.assertIn("—", out)

    def test_indicator_panel_distinguishes_no_data_from_fetch_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "indicators.json")
            snapshot = {"countries": {"ID": {"name": "印度尼西亚", "indicators": {
                "gdp_growth": {"status": "no-data", "observations": []},
                "inflation": {"status": "unavailable", "observations": []}}}},
                "indicators": {}, "refresh": {"status": "partial"}}
            with open(path, "w", encoding="utf-8") as f:
                import json
                json.dump(snapshot, f, ensure_ascii=False)
            out = _macro_indicator_panel(path)
            # 精简后不再逐格拉状态文案，改为统一「—」+ 注释说明；
            # 关键是不能把缺失写成 0。
            self.assertIn("—", out)
            self.assertIn("不代表零", out)
            self.assertNotIn("<span>0</span>", out)

    def test_country_coverage_has_all_members_and_separates_hk(self):
        out = _macro_country_coverage_panel({"country_coverage": {
            "id": {"count": 2, "latest": "2026-12-09"},
            "cn": {"count": 1, "latest": "2026-12-08"},
            "hk": {"count": 3, "latest": "2026-12-09"}}})
        self.assertEqual(out.count("<li>"), 14)
        self.assertIn("印度尼西亚<strong>2</strong>", out)
        self.assertIn("中国内地<strong>1</strong>", out)
        self.assertIn("中国香港<strong>3</strong>", out)

    def test_macro_indicator_table_shows_mainland_and_hong_kong_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "indicators.json")
            snapshot = {"countries": {
                "CN": {"name": "中国内地", "indicators": {}},
                "HK": {"name": "中国香港", "indicators": {}}},
                "indicators": {}, "refresh": {"status": "ok"}}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, ensure_ascii=False)
            out = _macro_indicator_panel(path)
        # 页面有两张表：先口径表（6 指标），后数据表（14 经济体）；取最后一张
        body = re.findall(r"<tbody>(.*?)</tbody>", out, re.S)[-1]
        self.assertEqual(body.count("<tr>"), 14)
        self.assertIn('<th scope="row">中国内地</th>', body)
        self.assertIn('<th scope="row">中国香港</th>', body)

    def test_weekly_report_creates_static_page_and_latest_link(self):
        with tempfile.TemporaryDirectory() as directory:
            old_out, old_site = render.OUT, render.SITE
            render.OUT = os.path.join(directory, "out")
            render.SITE = os.path.join(directory, "docs")
            os.makedirs(os.path.join(render.OUT, "macro-weekly"))
            report_path = os.path.join(render.OUT, "macro-weekly", "2026-12-06.md")
            with open(report_path, "w", encoding="utf-8") as f:
                f.write("# 10+3 周度宏观研究报告\n\n## 本周核心判断\n\n事实 [E1]。\n\n## 证据索引\n\n[E1](https://example.org) · 来源\n")
            try:
                out = _macro_weekly_panel()
                self.assertIn("2026-12-06", out)
                self.assertTrue(os.path.exists(os.path.join(render.SITE, "macro-weekly", "2026-12-06.html")))
                self.assertTrue(os.path.exists(os.path.join(render.SITE, "macro-weekly", "index.html")))
            finally:
                render.OUT, render.SITE = old_out, old_site


if __name__ == "__main__":
    unittest.main()
