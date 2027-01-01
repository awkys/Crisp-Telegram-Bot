"""Anonymous replays separating symptoms, recent purchases and actual conflicts."""

import unittest

from dialogue import decide_turn, remember_turn
from replay import replay_session
from support import Reply
from tests.test_replay import staff, user
from turns import record_reply


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, msg) for i, msg in enumerate(messages)], {})


MOVE = "您好，转移后还是不能用啊"
ACTIVE = "为什么不行了啊 我的还没过期呢啊"
DAYS = "但是我看不是还有四天吗"
PURCHASE = "之前买的套餐快用完了，又买了一个月，但是流量没有刷新"
CORRECTION = "我没过期，刚充值的"


class PeriodReviewTests(unittest.TestCase):
    def test_move_in_one_burst_is_not_an_attempted_import(self):
        for prior in ([], [staff(0, "已转移")]):
            for detail in ("不稳定", "也不行", "还是用不了", "连接不上"):
                rows = replay_session(prior + [user(78673000, MOVE), user(78674000, detail),
                                               user(78691000, "也不行"), user(78694000, "连接不上")], {})
                first, follow, later = rows
                self.assertEqual((first["topic"], first["outcome"]), ("迁移后导入", "answered"))
                self.assertIn("新站", first["reply"])
                self.assertTrue(follow["handoff"])
                self.assertIn("迁移", follow["reply"])
                self.assertNotIn("切换网络", follow["reply"])
                self.assertEqual(later["outcome"], "paused")

    def test_real_import_or_entitlement_failure_wins(self):
        for gap in (500, 15000):
            for result in ("新站没有套餐", "重新导入后还是不行", "已经更新了订阅还是不行", "转人工", "申请退款"):
                with self.subTest(gap=gap, result=result):
                    self.assertTrue(chat(MOVE, result, gap=gap)[-1]["handoff"])
        self.assertTrue(chat(MOVE, "不稳定")[-1]["handoff"])

    def test_validity_alone_is_not_a_conflicting_renewal_notice(self):
        for message in (ACTIVE, "我还没有过期，为什么不能用"):
            row, = chat(message)
            self.assertEqual((row["topic"], row["outcome"]), ("过期对象确认", "answered"))
            self.assertIn("剩余流量", row["reply"])
        self.assertEqual(chat(ACTIVE, "更新订阅报错")[-1]["topic"], "导入失败")
        self.assertEqual(chat(ACTIVE, "连接不上")[-1]["topic"], "连接故障")
        for report in ("我的套餐还没过期，怎么显示到期了", "为什么不行了，我还没过期还有余额",
                       "我刚付款了，网站显示已过期"):
            self.assertTrue(chat(report)[0]["handoff"])

    def test_known_platform_keeps_diagnosis_without_rechecking_billing(self):
        for device in ("Windows", "iOS"):
            first, clarify, later = chat(device + "连接不上", DAYS, "提示超时", gap=74000)
            self.assertEqual(clarify["topic"], "网络信息补充")
            self.assertIn(device, clarify["reply"])
            self.assertIn("重置日", clarify["reply"])
            self.assertEqual(later["topic"], "网络对照结果")
            self.assertFalse(any(row["handoff"] for row in (first, clarify, later)))

    def test_actual_renewal_notice_and_billing_evidence_override_clarification(self):
        session = {}
        reminder = Reply("续费提醒", "套餐到期了")
        remember_turn(session, "Windows连接不上", reminder, 2)
        record_reply(session, reminder, 2)
        for report in (ACTIVE, DAYS, "我的套餐显示已过期", "我还有余额，系统提示过期"):
            answer = decide_turn(report, session, {}, 76)
            self.assertTrue(answer.handoff, report)
            self.assertFalse(answer.check_renewal)
        for prefix in ((ACTIVE,), ("Windows连接不上", DAYS)):
            for report in ("网站提示过期", "系统显示套餐已过期", "我已扣款但没到账", "订单未生效"):
                self.assertTrue(chat(*prefix, report)[-1]["handoff"], report)
            for other in ("付款码提示过期", "如果网站提示过期呢", "我没扣款", "系统提示过期，现在好了"):
                self.assertNotEqual(chat(*prefix, other)[-1]["topic"], "到期争议")

    def test_repurchase_followup_rechecks_quota_not_expiry(self):
        first, review, after = chat(PURCHASE, CORRECTION, "转人工", gap=116000)
        self.assertEqual(first["topic"], "续费后流量")
        self.assertEqual((review["topic"], review["outcome"]), ("用量核实", "handoff"))
        self.assertIn("流量重置日", review["reply"])
        self.assertNotIn("查错站点", review["reply"])
        self.assertEqual(after["outcome"], "paused")
        merged, = chat(PURCHASE, CORRECTION, gap=500)
        self.assertEqual(merged["reply"], first["reply"])
        self.assertNotEqual(chat(CORRECTION)[0]["topic"], "用量核实")
        self.assertEqual(chat(PURCHASE, "已扣款但没到账")[-1]["topic"], "到账核实")
        self.assertEqual(chat(PURCHASE, "我要退款")[-1]["topic"], "退款")
        for gap in (500, 15000):
            self.assertTrue(chat(PURCHASE, "已过重置日，流量还是没恢复", gap=gap)[-1]["handoff"])
