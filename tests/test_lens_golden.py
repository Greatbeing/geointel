"""G3 回归：10+3 板块在「常量迁入 lenses/asean3.json」前后逐字一致。

金标准 tests/fixtures/asean3_golden.json 在重构前生成（GEOINTEL_WRITE_GOLDEN=1）。
"""
import hashlib
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import render  # noqa: E402

GOLDEN = os.path.join(ROOT, "tests", "fixtures", "asean3_golden.json")


def it(cat, title, src="src", region="", summary="", day=8, hour=0):
    return {"id": f"{src}-{title[:20]}", "category": cat, "title": title, "summary": summary,
            "published": f"2026-12-{day:02d}T{hour:02d}:00:00Z", "source": src,
            "link": "https://example.org/" + hashlib.sha1(title.encode("utf-8")).hexdigest()[:8],
            "region": region}


def fixture():
    items = [
        it("amro", "AMRO's 2026 Annual Consultation Report on the Philippines", "amro-main", "asean3", day=9),
        it("amro", "AMRO-CARF Joint Conference", "amro-main", "asean3", day=4),
        it("asean3", "ASEAN Economic Outlook report released", "asean-sec", "asean3", day=7),
        it("asean3", "Secretary-General received a delegation from Japan", "asean-sec", "asean3", day=7),
        it("asean3", "ASEAN youth video contest winners", "asean-sec", "asean3", day=6),
        it("official", "Bank of Thailand keeps policy rate unchanged", "bot", "th", day=10),
        it("official", "Monthly statistics bulletin", "dosm", "my", summary="monetary statistics", day=10),
        it("official", "Reserves Template - data.bnm.gov.my", "bnm", "my", day=10),
        it("official", "BSP: inflation eases in November", "bsp", "ph", day=9),
        it("official", "MAS bond auction results", "mas", "sg", day=9),
        it("finance", "Indonesia widens fiscal deficit as revenue slows", summary="budget gap", day=8),
        it("finance", "Vietnam GDP growth beats forecast", "gn-x", day=8, hour=3),
        it("finance", "Vietnam exports lift growth outlook", "gn-x", day=7),
        it("finance", "Vietnam inflation rises", "gn-x", day=6),
        it("finance", "Korea central bank signals rate cut", "gn-x", day=8, hour=5),
        it("finance", "China GDP slows as stimulus fades", "gn-china-econ", "asia", day=8),
        it("finance", "China GDP slows as stimulus fades", "gn-china-macro", "asia", day=8),
        it("macro_policy", "PBoC cuts reserve requirement", "gn-pboc", "asia", day=9),
        it("finance", "Brazil fiscal deficit widens", summary="budget", day=8),
        it("world", "Japan wins regional baseball championship", summary="sports", day=8),
        it("finance", "Hong Kong bond yields climb - Reuters", "gn-x", day=5),
        it("trade", "Cambodia trade deficit narrows", "gn-x", day=4),
        it("ifi", "ADB approves loan to Laos for fiscal reform", "adb-news", "asia", day=3),
        it("finance", "Myanmar kyat weakens, inflation surges", "gn-x", day=2),
        it("tech", "Singapore startup raises funding", "techcrunch", day=8),
    ]
    decisions = [
        {"question": "未来 90 天世界银行、亚行、亚投行贷款重点投向", "url": "/a.html", "day": "2026-12-09"},
        {"question": "未来 90 天全球利率中枢与主权评级", "url": "/b.html", "day": "2026-12-08"},
        {"question": "未来 90 天台积电亚利桑那产能", "url": "/c.html", "day": "2026-11-19"},
    ]
    return items, decisions


def snapshot():
    items, decisions = fixture()
    out = {"default": render.amro_material(items, decisions),
           "tight": render.amro_material(items, decisions, published_limit=2,
                                         regional_limit=4, decision_limit=1)}
    return json.loads(json.dumps(out, ensure_ascii=False, sort_keys=True, default=list))


class TestAsean3Golden(unittest.TestCase):
    def test_matches_golden(self):
        snap = snapshot()
        if os.environ.get("GEOINTEL_WRITE_GOLDEN") == "1":
            os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
            with open(GOLDEN, "w", encoding="utf-8", newline="\n") as f:
                json.dump(snap, f, ensure_ascii=False, sort_keys=True, indent=1)
        with open(GOLDEN, encoding="utf-8") as f:
            self.assertEqual(snap, json.load(f))

    def test_fixture_is_nontrivial(self):
        s = snapshot()["default"]
        self.assertGreaterEqual(len(s["published"]), 2)
        self.assertGreaterEqual(len(s["regional"]), 6)
        self.assertGreaterEqual(len(s["decisions"]), 1)


if __name__ == "__main__":
    unittest.main()
