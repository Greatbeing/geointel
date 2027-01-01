"""D② 最小切片：claims 进备忘录材料（从只写不读变成证据链）。全部离线。

覆盖：
- claims.for_items：按 item_id 批量查 claims，空/未知 id 不报错；
- decide.material：有 claims 的条目在行下附「↳ 值+单位｜上下文（item_id=…）」，
  无 claims 的条目输出与改造前逐字一致；
- decide.run_question：FTS 选中材料挂 claims 进提示词，memo json 的
  materials[].claims 带 value/unit/context/item_id，无 claims 的条目不添该键；
- grounding 一致性：claim 里才有的原文数字计入出处（不误报），编造数字仍被标出，
  item_id 十六进制里的数字不算出处（不误放行）。
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import claims  # noqa: E402
import decide  # noqa: E402
import score  # noqa: E402
import store  # noqa: E402

ITEM_ID = "abcd1234ef5678"
ITEM2_ID = "feedface0000"


def _item1():
    # 4.14% 故意放在摘要 200 字截断之后：只有 claims 能把它带进材料
    return {"id": ITEM_ID, "source": "federalreserve", "region": "us",
            "category": "macro_policy", "title": "Federal Reserve policy update",
            "link": "https://example.org/fed",
            "summary": "无关铺垫 " * 50 + "利率维持在 4.14% 目标区间。",
            "published": "2026-12-05T00:00:00Z", "weight": 1.0}


def _item2():
    return {"id": ITEM2_ID, "source": "reuters", "region": "us",
            "category": "finance",
            "title": "Treasury policy update on liquidity",
            "link": "https://example.org/treasury",
            "summary": "No numeric claims here.",
            "published": "2026-12-05T01:00:00Z", "weight": 1.0}


def _memo_body(extra_fact=""):
    meta = {
        "scenarios": [{"name": "情景A", "prob": 55}, {"name": "情景B", "prob": 45}],
        "triggers": [{"id": "t1", "type": "value", "threshold": 4.5,
                      "series": "DGS10", "op": ">=", "window": 1,
                      "description": "10年期美债收益率升破4.5%",
                      "action": "调整对冲比例"}],
        "confidence": "medium", "review_date": "2027-03-08",
        "forecasts": [
            {"id": "f1", "question": "DGS10 >= 4.5 by 12-12", "prob": 40,
             "resolution": {"series": "DGS10", "op": ">=", "value": 4.5,
                            "date": "2026-12-12"}},
            {"id": "f2", "question": "USDCNY >= 7.2 by 12-15", "prob": 35,
             "resolution": {"series": "USDCNY", "op": ">=", "value": 7.2,
                            "date": "2026-12-15"}},
            {"id": "f3", "question": "DGS10 >= 4.0 by 03-08", "prob": 60,
             "resolution": {"series": "DGS10", "op": ">=", "value": 4.0,
                            "date": "2027-03-08"}},
        ],
    }
    return ("```json\n" + json.dumps(meta, ensure_ascii=False) + "\n```\n\n"
            "# 测试问题\n\n"
            "## 1. 问题与边界\n最晚决策点：2026-12-20。\n\n"
            "## 2. 已知事实\n"
            "联邦基金利率目标区间为 4.14% ——（Federal Reserve，2026-12-05）[1]。\n"
            + extra_fact)


class TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = store.DB
        store.DB = os.path.join(self.tmp.name, "intel.db")

    def tearDown(self):
        store.DB = self._old
        self.tmp.cleanup()


class ForItemsTest(TempDB):
    def test_returns_claims_grouped_by_item_id(self):
        it1, it2 = _item1(), _item2()
        store.upsert_many([it1, it2])
        claims.extract_items([it1, it2])
        got = claims.for_items([ITEM_ID, ITEM2_ID, "missing", ITEM_ID, "", None])
        self.assertEqual(list(got.keys()), [ITEM_ID])
        self.assertEqual(len(got[ITEM_ID]), 1)
        c = got[ITEM_ID][0]
        self.assertEqual(c["item_id"], ITEM_ID)
        self.assertAlmostEqual(c["value"], 4.14)
        self.assertEqual(c["unit"], "%")
        self.assertIn("4.14%", c["context"])

    def test_empty_input_does_not_touch_db(self):
        self.assertEqual(claims.for_items([]), {})
        self.assertEqual(claims.for_items(None), {})
        self.assertEqual(claims.for_items(["", "  "]), {})


class MaterialClaimsTest(unittest.TestCase):
    def _items(self):
        return [
            {"id": ITEM_ID, "source": "csis", "published": "2026-11-22T12:00:00Z",
             "title": "Fed holds", "summary": "s", "link": "https://example.org/a",
             "claims": [{"item_id": ITEM_ID, "value": 4.14, "unit": "%",
                         "context": "联邦基金利率目标区间 4.14%"}]},
            {"id": ITEM2_ID, "source": "reuters", "published": "2026-11-22T10:00:00Z",
             "title": "No claims", "summary": "s", "link": ""},
        ]

    def test_claim_summary_under_its_item_line(self):
        lines = decide.material(self._items()).splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("[1] "))
        self.assertTrue(lines[1].startswith("  ↳ "))
        self.assertIn("4.14%", lines[1])
        self.assertIn("联邦基金利率目标区间 4.14%", lines[1])
        self.assertIn("item_id=" + ITEM_ID, lines[1])
        self.assertTrue(lines[2].startswith("[2] "))
        self.assertNotIn("↳", lines[2])

    def test_item_without_claims_renders_unchanged(self):
        old = {"source": "csis", "published": "2026-11-22T12:00:00Z",
               "title": "Fed holds", "summary": "s", "link": "https://example.org/a"}
        self.assertEqual(
            decide.material([old]),
            "[1] (CSIS · 2026-11-22) Fed holds — s https://example.org/a")
        for it in self._items():
            stripped = {k: v for k, v in it.items() if k != "claims"}
            self.assertNotIn("↳", decide.material([stripped]))

    def test_claim_line_formatting(self):
        self.assertEqual(
            decide._claim_line({"value": 16.0, "unit": "亿美元", "context": "贷款 16 亿美元"},
                               "id1"),
            "  ↳ 16亿美元｜贷款 16 亿美元（item_id=id1）")
        self.assertEqual(
            decide._claim_line({"value": 26, "unit": "bp", "context": ""}, "id1"),
            "  ↳ 26 bp（item_id=id1）")
        # 没有上下文时不留裸分隔符
        self.assertNotIn("｜", decide._claim_line({"value": 2.5, "unit": "%",
                                                   "context": None}, "id1"))

    def test_attach_claims_skips_lookup_without_ids_and_degrades_on_error(self):
        items = [{"source": "csis", "published": "2026-11-22T12:00:00Z",
                  "title": "No id", "summary": "s", "link": ""}]
        out = decide.attach_claims(items)
        self.assertEqual(out, items)
        self.assertNotIn("claims", out[0])
        with mock.patch.object(decide.claims, "for_items",
                               side_effect=RuntimeError("db down")):
            out = decide.attach_claims([dict(_item1())])
        self.assertNotIn("claims", out[0])

    def test_grounding_material_strips_item_id_digits_only(self):
        it = dict(_item1())
        it["claims"] = [{"item_id": ITEM_ID, "value": 4.14, "unit": "%",
                         "context": "利率维持在 4.14%"}]
        raw = decide.material([it])
        clean = decide.grounding_material([it])
        self.assertIn(ITEM_ID, raw)          # 提示词材料保留 item_id 供回查
        self.assertNotIn(ITEM_ID, clean)     # 接地校验去掉标识符
        self.assertNotIn("item_id", clean)
        self.assertIn("4.14%", clean)        # claim 证据数字保留


class GroundingConsistencyTest(TempDB):
    DATA = {"scenarios": [{"name": "A", "prob": 55}, {"name": "B", "prob": 45}],
            "triggers": []}

    def _seed(self):
        it1, it2 = _item1(), _item2()
        store.upsert_many([it1, it2])
        claims.extract_items([it1, it2])
        return store.search("Federal Reserve policy update", limit=10, days=30)

    def test_claim_restores_provenance_for_truncated_summary(self):
        raw_items = self._seed()
        self.assertEqual(len(raw_items), 2)
        # 原文摘要被 200 字截断，4.14 不在材料里
        self.assertNotIn("4.14", decide.material(raw_items))
        attached = decide.attach_claims(raw_items)
        self.assertIn("4.14%", decide.material(attached))
        body = ("## 2. 已知事实\n联邦基金利率目标区间为 4.14% ——"
                "（Federal Reserve，2026-12-05）[1]。\n")
        g_without = score.check_grounding(
            self.DATA, body, materials_text=decide.material(raw_items))
        g_with = score.check_grounding(
            self.DATA, body, materials_text=decide.grounding_material(attached))
        self.assertIn(4.14, g_without["unsupported_numbers"])
        self.assertNotIn(4.14, g_with["unsupported_numbers"])
        self.assertEqual(g_with["unsupported_numbers"], [])

    def test_hallucinated_number_still_flagged_with_claims(self):
        raw_items = self._seed()
        attached = decide.attach_claims(raw_items)
        body = ("## 2. 已知事实\n联邦基金利率目标区间为 4.14% ——"
                "（Federal Reserve，2026-12-05）[1]。\n"
                "违约率升至 9.87% ——（某报告，2026-12-01）[2]。\n")
        g = score.check_grounding(self.DATA, body,
                                  materials_text=decide.grounding_material(attached))
        self.assertIn(9.87, g["unsupported_numbers"])
        self.assertNotIn(4.14, g["unsupported_numbers"])

    def test_item_id_digits_are_not_grounding_evidence(self):
        attached = decide.attach_claims(self._seed())
        body = ("## 2. 已知事实\n某说法为 1234% ——（某来源，2026-12-01）[1]。\n")
        g_raw = score.check_grounding(
            self.DATA, body, materials_text=decide.material(attached))
        g_clean = score.check_grounding(
            self.DATA, body, materials_text=decide.grounding_material(attached))
        # item_id 里的 "1234" 若不过滤会把编造数字误放行
        self.assertNotIn(1234.0, g_raw["unsupported_numbers"])
        self.assertIn(1234.0, g_clean["unsupported_numbers"])


class RunQuestionClaimsTest(TempDB):
    NOW = datetime(2026, 12, 8, 1, 0, 0, tzinfo=timezone.utc)

    def _run(self, slug="claims1", body=None):
        it1, it2 = _item1(), _item2()
        store.upsert_many([it1, it2])
        claims.extract_items([it1, it2])
        out_dir = os.path.join(self.tmp.name, "decisions")
        os.makedirs(out_dir, exist_ok=True)
        captured = {}

        def fake_chat(messages, **_kw):
            captured["prompt"] = messages[1]["content"]
            return body or _memo_body()

        with mock.patch.object(decide.llm, "_chat_messages", side_effect=fake_chat), \
                mock.patch.object(decide.scoring, "record_structural", return_value={}):
            slug, ok, detail = decide.run_question(
                {"question": "Federal Reserve policy update", "days": 30,
                 "horizon": 90, "slug": slug}, out_dir, self.NOW)
        saved = None
        path = os.path.join(out_dir, "2026-12-08-%s.json" % slug)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
        return slug, ok, detail, captured, saved

    def test_prompt_and_memo_json_carry_claims(self):
        slug, ok, detail, captured, saved = self._run()
        self.assertTrue(ok, detail)
        prompt = captured["prompt"]
        self.assertIn("[1] ", prompt)
        self.assertIn("[2] ", prompt)
        self.assertIn("↳ 4.14%｜", prompt)
        self.assertIn("item_id=" + ITEM_ID, prompt)
        # claim 行挂在 [1] 之下、[2] 之前
        self.assertLess(prompt.index("[1] "), prompt.index("↳ 4.14%"))
        self.assertLess(prompt.index("↳ 4.14%"), prompt.index("[2] "))
        self.assertEqual(prompt.count("↳"), 1)

        mats = saved["materials"]
        self.assertEqual(len(mats), 2)
        self.assertEqual(mats[0]["n"], 1)
        self.assertEqual(len(mats[0]["claims"]), 1)
        c = mats[0]["claims"][0]
        self.assertAlmostEqual(c["value"], 4.14)
        self.assertEqual(c["unit"], "%")
        self.assertIn("4.14%", c["context"])
        self.assertEqual(c["item_id"], ITEM_ID)
        self.assertNotIn("claims", mats[1])  # 无 claims 的条目不添键
        # 接地：4.14 由 claim 带进材料 → 有出处，不误报
        self.assertIn("grounding", saved)
        self.assertEqual(saved["grounding"]["unsupported_numbers"], [])
        self.assertGreaterEqual(saved["grounding"]["checked"], 1)
        self.assertNotIn("grounding:", detail)

    def test_run_question_grounding_flags_fabricated_number(self):
        body = _memo_body("违约率升至 9.87% ——（某报告，2026-12-01）[2]。\n")
        _slug, ok, _detail, _captured, saved = self._run(slug="claims2", body=body)
        self.assertTrue(ok)
        self.assertIn(9.87, saved["grounding"]["unsupported_numbers"])
        self.assertNotIn(4.14, saved["grounding"]["unsupported_numbers"])


if __name__ == "__main__":
    unittest.main()
