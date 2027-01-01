"""Offline replays separating speed complaints from actual failed tests."""

import unittest

from replay import replay_session
from tests.test_replay import staff, user


def chat(*messages, gap=11000):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], {})


SPEED = ("这网速能解决吗，不敢续费啊", "已经浪费一个月了")
SLOW = ("你好这个加载很慢", "一点都不快")
APPS = "卡得很，油管也卡推特也卡"


class SpeedReviewTests(unittest.TestCase):
    def test_complaint_then_real_failed_test(self):
        events = [user(0, SPEED[0]), user(11000, SPEED[1]), user(126000, APPS),
                  staff(2345000, "请试试其他节点"), user(5258000, "都试过了 节点都卡")]
        first, clarify, compare, failed = replay_session(events, {})
        self.assertEqual(first["topic"], "速度与选线")
        self.assertEqual((clarify["topic"], clarify["outcome"]), ("线路范围", "answered"))
        self.assertIn("普通网页", clarify["reply"])
        self.assertIn("Wi-Fi", compare["reply"])
        self.assertEqual((failed["topic"], failed["outcome"]), ("网络复查", "handoff"))

    def test_emphasis_does_not_count_as_testing_or_block_staff(self):
        events = [user(0, {}, type="image"), user(1000, SLOW[0]), user(6000, SLOW[1]),
                  user(47000, {}, type="image"), user(50000, "人工")]
        _, first, explain, _, request = replay_session(events, {})
        self.assertNotEqual(first["reply"], explain["reply"])
        self.assertIn("测速", explain["reply"])
        self.assertEqual((request["topic"], request["outcome"]), ("人工", "handoff"))
        self.assertIn("列表", chat(*SLOW, "这个节点选择我也不会啊")[-1]["reply"])
        for parts in (SPEED, SLOW):
            one, = chat(*parts, gap=500)
            self.assertEqual(one["outcome"], "answered")
            self.assertTrue(chat(*parts, parts[-1])[-1]["repeat"])
            self.assertTrue(chat("换过热点，网速很慢", parts[-1])[-1]["handoff"])
            self.assertTrue(chat(*parts, "所有节点都慢")[-1]["handoff"])

    def test_new_test_results_and_questions_are_different(self):
        for result in ("两边都慢", "Wi-Fi和手机热点都很慢", "手机流量也很慢"):
            self.assertTrue(chat(*SPEED, APPS, result)[-1]["handoff"])
        for question in ("两边都慢？", "如果两边都慢怎么办", "没试过，两个网络都慢吗"):
            self.assertFalse(chat(*SPEED, APPS, question)[-1]["handoff"])

    def test_complaints_and_refunds_are_still_handled(self):
        for request in ("我要投诉", "要求补偿", "已经浪费一个月了，给我补偿", "申请补偿时间", "请退费", "人工"):
            row = chat(*SPEED, request)[-1]
            self.assertTrue(row["handoff"], request)
        for other in ("不需要补偿", "我没说要投诉"):
            self.assertFalse(chat(*SPEED, other)[-1]["handoff"])
        self.assertNotEqual(chat("已经浪费一个月了")[0]["topic"], "线路范围")

    def test_all_apps_after_connecting_is_not_an_installer_error(self):
        events = [user(0, "连上了但是打不开"), user(272000, "是什么原因"), user(283000, "所有软件都打不开")]
        row = replay_session(events, {})[-1]
        self.assertEqual((row["topic"], row["outcome"]), ("网页访问排查", "answered"))
        self.assertIn("闪退", row["reply"])
        self.assertNotIn("下载", row["reply"])
        for result, topic in (("是闪退", "启动排查"), ("断开后正常", "网络对照结果"),
                              ("断开后还是打不开", "网络对照结果"), ("能打开没内容", "网页访问排查")):
            self.assertEqual(chat("连上了但是打不开", "全部应用都打不开", result)[-1]["topic"], topic)
        self.assertNotEqual(chat("所有软件都打不开")[0]["topic"], "网页访问排查")
        self.assertNotEqual(chat("连上了但是打不开", "软件安装包打不开")[-1]["topic"], "网页访问排查")
