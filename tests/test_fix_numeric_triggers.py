"""fix_numeric_triggers：把数值判据的 count 触发器改成 value。

判据要稳：改错方向的自动绑定比「数文章」更危险（会产出假告警），
所以每条迁移都要能被这条测试复现。
"""
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import fix_numeric_triggers as fx  # noqa: E402
import trigger_lint as tl  # noqa: E402


def trig(**kw):
    base = {"id": "t1", "type": "count", "description": "", "threshold": 3,
            "keywords": ["alpha", "beta"]}
    base.update(kw)
    return base


class PlanChangesTest(unittest.TestCase):
    def test_inferable_numeric_becomes_value_with_series(self):
        changes = fx.plan_changes(trig(description="美元指数跌破 120.0"))
        self.assertEqual(changes["type"], "value")
        self.assertEqual(changes["series"], "DTWEXBGS")
        self.assertEqual(changes["op"], "<=")
        self.assertEqual(changes["type_fixed_from"], "count")

    def test_direction_follows_description(self):
        # 方向必须来自描述本身，不能反过来猜
        up = fx.plan_changes(trig(description="美元/日元升破 165.0"))
        self.assertEqual((up["series"], up["op"]), ("USDJPY", ">="))

    def test_uninferable_numeric_becomes_manual_value(self):
        # 2s10s 利差没有直接序列：翻成 value 后走「需人工读数」，不硬猜
        changes = fx.plan_changes(trig(description="2s10s 期限利差扩大 30bp"))
        self.assertEqual(changes["type"], "value")
        self.assertNotIn("series", changes)

    def test_waived_trigger_keeps_count(self):
        # 「≥150 亿美元主权贷款」数的是宣布次数，150 亿是事件规模门槛
        d, tid = list(fx.WAIVERS)[0]
        changes = fx.plan_changes(trig(description="宣布 ≥150 亿美元主权贷款", id=tid), d)
        self.assertEqual(changes, {"type_reviewed": True})
        self.assertNotIn("type", changes)

    def test_waiver_is_idempotent(self):
        d, tid = list(fx.WAIVERS)[0]
        t = trig(description="宣布 ≥150 亿美元主权贷款", id=tid, type_reviewed=True)
        self.assertIsNone(fx.plan_changes(t, d))

    def test_already_value_is_untouched(self):
        self.assertIsNone(fx.plan_changes(trig(type="value",
                                               description="美元指数跌破 120.0")))

    def test_plain_count_is_untouched(self):
        self.assertIsNone(fx.plan_changes(trig(description="稀土出口管制升级")))


class ExplicitFieldTest(unittest.TestCase):
    """备忘录里已经写好的 series/op 必须保留，不能被推断覆盖。

    实测：这些触发器本来就带着 series="DFF"、op=">="、window=1，
    只是 type=count 让它们被完全忽略。从零重推会丢掉作者指定的口径。
    """

    def test_explicit_series_and_op_are_kept(self):
        t = trig(description="美联储降息 25bp，基准利率下限 4.14%",
                 series="DFF", op=">=", window=1)
        c = fx.plan_changes(t)
        self.assertEqual(c["type"], "value")
        self.assertEqual((c["series"], c["op"], c["window"]), ("DFF", ">=", 1))

    def test_explicit_series_wins_over_inference(self):
        # 描述会被推成 DTWEXBGS，但作者写的是 DFF
        t = trig(description="美元指数跌破 120.0", series="DFF", op="<=")
        self.assertEqual(fx.plan_changes(t)["series"], "DFF")

    def test_series_without_op_and_no_direction_goes_manual(self):
        # 有序列却定不了方向：不能硬给 series——eval_value_trigger 缺 op 时
        # 会用默认 ">="，等于静默按可能错误的方向判定
        t = trig(description="基准利率 4.14% 附近", series="DFF")
        c = fx.plan_changes(t)
        self.assertEqual(c["type"], "value")
        self.assertNotIn("series", c)
        self.assertNotIn("op", c)

    def test_empty_series_string_is_treated_as_absent(self):
        t = trig(description="美元指数跌破 120.0", series="", op="")
        c = fx.plan_changes(t)
        self.assertEqual((c["series"], c["op"]), ("DTWEXBGS", "<="))


class ExtractLevelTest(unittest.TestCase):
    """价位必须从描述里解析：count 型的 threshold 是文章条数，不是价位。

    第一版没做这一步，直接拿行情值去比条数阈值，一上线就产出 4 条假告警
    （美元/日元 161.33 >= 3、10 年期美债 4.88 >= 3 ……）。
    """

    def test_plain_level(self):
        self.assertEqual(fx.extract_level("美元/日元升破 165.0"), 165.0)
        self.assertEqual(fx.extract_level("美元指数跌破 120.0"), 120.0)

    def test_persistence_and_change_units_are_skipped(self):
        # "3 个交易日" 是持续性要求、"10 年期" 是期限、"25bp" 是变动幅度
        self.assertEqual(fx.extract_level("10年期美债收益率突破3个交易日、5.00%"), 5.0)
        self.assertEqual(fx.extract_level("美联储再次加息 25bp，联邦基金利率上限 4.0% 以下"), 4.0)

    def test_no_level(self):
        self.assertIsNone(fx.extract_level("稀土出口管制升级"))
        self.assertIsNone(fx.extract_level("2s10s 期限利差扩大 30bp"))


class GuardTest(unittest.TestCase):
    """转换后立刻 fired 的一律不转：历史触发器不该在迁移当天就报警。"""

    def test_fires_immediately_is_blocked(self):
        t = trig(description="美元/日元升破 165.0")
        changes, note = fx.plan_for(t, eval_fn=lambda _t: ("fired", "USDJPY 170"))
        self.assertIsNone(changes)
        self.assertIn("立刻触发", note)

    def test_not_fired_is_allowed(self):
        t = trig(description="美元/日元升破 165.0")
        changes, note = fx.plan_for(t, eval_fn=lambda _t: ("not-fired", "161"))
        self.assertEqual(changes["series"], "USDJPY")
        self.assertEqual(note, "")

    def test_stale_series_is_blocked(self):
        t = trig(description="美元/日元升破 165.0")
        changes, note = fx.plan_for(t, eval_fn=lambda _t: ("stale", "30 天前"))
        self.assertIsNone(changes)
        self.assertIn("过期", note)


class ThresholdSemanticsTest(unittest.TestCase):
    def test_level_replaces_count_threshold_and_old_one_is_kept(self):
        t = trig(description="美元/日元升破 165.0", threshold=3)
        c = fx.plan_changes(t)
        self.assertEqual(c["threshold"], 165.0)      # 价位
        self.assertEqual(c["count_threshold"], 3)    # 原条数阈值留档

    def test_without_level_threshold_is_untouched(self):
        # 没有价位就只改 type，绝不能把条数阈值当价位用
        t = trig(description="2s10s 期限利差扩大 30bp", threshold=5)
        c = fx.plan_changes(t)
        self.assertEqual(c["type"], "value")
        self.assertNotIn("threshold", c)
        self.assertNotIn("series", c)


class LintWaiverTest(unittest.TestCase):
    def test_type_reviewed_suppresses_numeric_as_count(self):
        t = trig(description="宣布 ≥150 亿美元主权贷款", type_reviewed=True)
        self.assertEqual([f.code for f in tl.lint_trigger(t)], [])

    def test_without_waiver_still_reported(self):
        t = trig(description="宣布 ≥150 亿美元主权贷款")
        self.assertIn("numeric-as-count", [f.code for f in tl.lint_trigger(t)])


class ApplyTest(unittest.TestCase):
    def test_apply_writes_value_and_keeps_backup(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "decisions")
            os.makedirs(src)
            memo = {"question": "q", "triggers": [
                trig(id="t1", description="美元指数跌破 120.0"),
                trig(id="t2", description="稀土出口管制升级"),
            ]}
            path = os.path.join(src, "2026-12-12-demo-90d.json")
            with io.open(path, "w", encoding="utf-8") as f:
                json.dump(memo, f, ensure_ascii=False, indent=1)

            # 注入 eval_fn：plan_for 的硬守卫会读本地行情，本机数据过期时会把改动拦下来
            # （"序列数据已过期"）——测试不该依赖本地库的新鲜度。
            plan = fx.scan(src, eval_fn=lambda *a, **k: ("not-fired", ""))
            self.assertEqual(sum(len(t) for _p, _d, t in plan), 1)
            bdir = os.path.join(d, "backups")
            n, backup = fx.apply(plan, src, stamp="20260101T000000Z", backup_root=bdir)
            self.assertEqual(n, 1)
            self.assertTrue(os.path.isdir(backup))

            with io.open(path, encoding="utf-8") as f:
                after = json.load(f)
            self.assertEqual(after["triggers"][0]["type"], "value")
            self.assertEqual(after["triggers"][0]["series"], "DTWEXBGS")
            self.assertEqual(after["triggers"][1]["type"], "count")  # 未被波及
            # 幂等：再跑一遍不应再有改动
            self.assertEqual(fx.scan(src), [])


if __name__ == "__main__":
    unittest.main()