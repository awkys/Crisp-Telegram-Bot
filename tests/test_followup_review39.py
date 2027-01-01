"""Synthetic multi-turn follow-ups. Each replay uses empty local rules."""

import unittest

from replay import replay_session
from tests.test_replay import user


PERIOD = ("这个包月的是从今天开始算的吗", "还是说到下个月一号自动清空")
BUTTONS = ("请问怎么用", "这个网址", "这些是下载还是？")
VERIFY = ("发声位置验证错误", "发生未知验证错误")
MOVE = ("转移之后不能用了", "什么情况啊", "之前那个还能用，转移之后又不能用了")


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], {})


class FollowupReviewTests(unittest.TestCase):
    def test_precise_questions_survive_merging_and_immediate_repeats_do_not_send(self):
        for parts, detail in ((PERIOD, "每 30 天"), (BUTTONS, "按钮"), (VERIFY, "未知验证错误")):
            with self.subTest(parts=parts):
                merged, = chat(*parts, gap=900)
                first, *_, last, repeat = chat(*parts, parts[-1])
                self.assertNotEqual(first["reply"], last["reply"])
                self.assertIn(detail, last["reply"])
                self.assertEqual(merged["reply"], last["reply"])
                self.assertTrue(repeat["repeat"])
                self.assertIsNone(repeat["reply"])

    def test_new_request_and_private_material_take_priority_over_a_followup(self):
        for parts in (PERIOD, BUTTONS, VERIFY):
            for msg, expected in (("申请退款", "退款"), ("网站密码忘了", "网站密码"),
                                  ("连接不上", "连接故障"), ("验证码 123456", "敏感资料")):
                with self.subTest(parts=parts, msg=msg):
                    row, = chat(*parts, msg, gap=500)
                    self.assertEqual(row["topic"], expected)
                    self.assertNotIn("123456", str(row))

    def test_reset_date_dispute_is_not_a_calendar_assumption(self):
        for msg in ("我已经过了重置日，流量也没恢复", "下次重置日已经过了，流量还是0",
                    "重置日到了，流量没有刷新"):
            for gap in (900, 15000):
                row = chat(*PERIOD, msg, gap=gap)[-1]
                self.assertEqual((row["topic"], row["outcome"]), ("用量核实", "handoff"))
                self.assertIn("不要重复购买", row["reply"])
        for msg in ("找不到重置日", "已经过了30天也没重置", "那什么时候清零"):
            row = chat(*PERIOD, msg)[-1]
            self.assertEqual(row["outcome"], "answered")
            self.assertIn("周期说明", row["reply"])
        for msg in ("如果过了重置日流量还是没有恢复", "重置日还没到", "过了重置日流量没恢复，现在恢复了"):
            self.assertFalse(chat(*PERIOD, msg)[-1]["handoff"])

    def test_installation_and_import_are_distinct(self):
        for msg, phrase in (("我已经下载了", "已安装"), ("找不到一键导入", "直接登录客户端"),
                            ("那个按钮点不动", "按钮上的文字")):
            row = chat(*BUTTONS, msg)[-1]
            self.assertEqual(row["outcome"], "answered")
            self.assertIn(phrase, row["reply"])
        self.assertNotEqual(chat("我已经下载了")[0]["topic"], "安装后导入")
        install, next_step, repeat = chat(*BUTTONS, "我已经下载了", "找不到一键导入", "找不到一键导入")[-3:]
        self.assertEqual((install["topic"], next_step["topic"]), ("安装后导入", "导入步骤"))
        self.assertTrue(repeat["repeat"])
        for button, topic in (("下载客户端", "下载安装"), ("一键导入", "导入步骤")):
            self.assertEqual(chat(*BUTTONS, "那个按钮点不动", button)[-1]["topic"], topic)

    def test_missing_new_plan_and_missing_subscription_are_different(self):
        for msg in ("没有套餐", "新站还没显示套餐", "看不到有效套餐", "新站说我没有购买套餐"):
            with self.subTest(msg=msg):
                row = chat(*MOVE, msg)[-1]
                self.assertEqual((row["topic"], row["outcome"]), ("迁移后核实", "handoff"))
                self.assertFalse(chat(msg)[0]["handoff"])
        for msg in ("有套餐但是没有订阅", "没看到新订阅", "新站没有订阅"):
            row = chat(*MOVE, msg)[-1]
            self.assertIn("导入新订阅", row["reply"])
            self.assertFalse(row["handoff"])
        rows = chat(*MOVE, "没有", "没有套餐")
        self.assertIn("还是客户端", rows[-2]["reply"])
        self.assertTrue(rows[-1]["handoff"])
        for msg in ("如果新站没有套餐呢", "我说的不是新站没有套餐", "新站没有套餐了，现在恢复了",
                    "新站有套餐，旧站没有套餐"):
            self.assertFalse(chat(*MOVE, msg)[-1]["handoff"])
        self.assertEqual(chat(*MOVE, "申请退款")[-1]["topic"], "退款")

    def test_known_location_does_not_prove_an_unknown_apple_login(self):
        for location in ("在系统设置里", "iCloud"):
            with self.subTest(location=location):
                for gap in (900, 15000):
                    row = chat(*VERIFY, location, gap=gap)[-1]
                    self.assertEqual((row["topic"], row["outcome"]), ("系统验证确认", "answered"))
                repeat, risk = chat(*VERIFY, location, location, "是陌生账号")[-2:]
                self.assertTrue(repeat["repeat"])
                self.assertEqual((risk["topic"], risk["outcome"]), ("登录位置核实", "handoff"))
                own = chat(*VERIFY, location, "是我自己的")[-1]
                self.assertEqual(own["topic"], "个人苹果账号")
                self.assertFalse(own["handoff"])
                for msg in ("显示别人的账号", "不是自己的账号", "还是退不出来了"):
                    self.assertTrue(chat(*VERIFY, location, msg)[-1]["handoff"])
                self.assertFalse(chat(*VERIFY, location, "不是陌生账号")[-1]["handoff"])
        self.assertEqual(chat(*VERIFY, "登录的是网站")[-1]["topic"], "网站登录")
        self.assertEqual(chat(*VERIFY, "在App Store", "共享账号")[-1]["topic"], "商店报错确认")

    def test_failed_retries_are_not_a_repeat_or_a_hypothesis(self):
        for detail in ("两个账号都显示未知验证错误", "换了账号还是发生未知验证错误"):
            for gap in (900, 15000):
                row = chat(*VERIFY, detail, gap=gap)[-1]
                self.assertTrue(row["handoff"])
                self.assertFalse(row["repeat"])
            for msg in ("如果" + detail + "怎么办", detail + "，现在好了"):
                self.assertFalse(chat(*VERIFY, msg)[-1]["handoff"])
        self.assertTrue(chat(*VERIFY, "在App Store", "两个账号都显示未知验证错误")[-1]["handoff"])
