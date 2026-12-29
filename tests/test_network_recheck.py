"""Offline checks for ambiguous node questions and completed network tests."""

import unittest

from network_followup import network_followup
from replay import replay_session
from support import Reply, SPEED_REPLY, compact
from tests.test_replay import staff, user


RULES = {"节点|卡": "通用排查", "便宜": "套餐说明"}


def chat(*parts, gap=5000):
    return replay_session([user(i * gap, text) for i, text in enumerate(parts)], RULES)


class NetworkRecheckTests(unittest.TestCase):
    def test_comparisons_already_failed_on_first_contact(self):
        for report in (
            "你好，我的梯子用不了了，我充了一年的钱，用热点也不行",
            "用手机热点还是连不上",
            "都试过了节点都卡这个月突然变成这样子了，之前都挺快的",
            "已经全部试了，所有线路都很慢",
        ):
            with self.subTest(report=report):
                first, later = chat(report, "在吗")
                self.assertEqual((first["topic"], first["outcome"]), ("网络复查", "handoff"))
                self.assertNotIn("更新订阅", first["reply"])
                self.assertEqual(later["outcome"], "paused")

    def test_proposed_negative_or_resolved_tests_do_not_escalate(self):
        for text in (
            "如果用热点也不行怎么办？", "我还没用热点也不行", "不用热点也不行",
            "用热点也不行吗？", "用热点可以了", "如果都试过了节点都卡怎么办",
            "都试过了节点都卡吗？", "都试过了节点都卡这个月已经恢复正常了",
            "支付失败，用热点也不行", "我要退款，用热点也不行",
        ):
            with self.subTest(text=text):
                self.assertIsNone(network_followup(compact(text), "连接故障", Reply("未匹配", None)))

    def test_slow_carrier_and_incomplete_node_status(self):
        for text in ("网好卡电信的", "最近网速好卡，中国联通宽带"):
            self.assertEqual(chat(text)[0]["reply"], SPEED_REPLY.content)
        self.assertNotEqual(chat("电信的手机卡")[0]["reply"], SPEED_REPLY.content)
        incomplete, = chat("全部节点显示…")
        self.assertEqual(incomplete["topic"], "网络信息补充")
        self.assertIn("具体显示什么", incomplete["reply"])
        self.assertNotEqual(chat("全部节点显示超时")[0]["topic"], incomplete["topic"])

    def test_scan_prompt_and_export_need_different_information(self):
        scan, = chat("现在选择节点怎么都要扫码")
        self.assertEqual(scan["topic"], "导入状态核对")
        for word in ("添加订阅", "节点列表", "不要发送二维码"):
            self.assertIn(word, scan["reply"])
        self.assertNotEqual(chat("如何扫码支付")[0]["topic"], scan["topic"])
        export, = chat("之前说可以导出欧洲节点是吗？在哪里导出呢")
        self.assertEqual(export["topic"], "线路列表")
        self.assertIn("是否支持导出", export["reply"])
        self.assertIn("网站名称", export["reply"])
        self.assertIn("客户端名称", export["reply"])
        for text in ("怎么导入欧洲节点", "怎么导出订单", "节点连不上，怎么导出日志"):
            self.assertNotEqual(chat(text)[0]["topic"], export["topic"])

    def test_region_advice_then_failed_switch(self):
        question = "哦，日本节点会好一些是吧？我以为只有美国节点可以呢"
        follow = "那如果用其他呢？"
        comparison = "这个换日本的节点还是这样啊"
        for gap in (400, 5000):
            items = [user(0, question), user(gap, follow), user(11000, comparison)]
            rows = replay_session(items, RULES)
            self.assertIn(rows[0]["topic"], {"速度与选线", "线路列表"})
            self.assertIn("取决于", rows[0]["reply"])
            if gap == 5000:
                self.assertEqual(rows[0]["topic"], "速度与选线")
                self.assertEqual(rows[1]["topic"], "线路列表")
                self.assertNotEqual(rows[1]["reply"], rows[0]["reply"])
            self.assertEqual((rows[-1]["topic"], rows[-1]["outcome"]), ("网络复查", "handoff"))
        self.assertNotEqual(chat(follow)[0]["topic"], "线路列表")
        self.assertNotEqual(chat("苹果账号", follow)[-1]["topic"], "线路列表")

    def test_price_question_does_not_assume_cause_or_upsell(self):
        for gap in (300, 6000):
            rows = chat("是节点不行吧", "是节点便宜网速慢吗", gap=gap)
            if gap == 6000:
                self.assertEqual(rows[0]["topic"], "线路范围")
            self.assertEqual(rows[-1]["topic"], "速度与选线")
            self.assertIn("仅凭价格无法判断", rows[-1]["reply"])
            self.assertFalse(any(row["handoff"] or row["repeat"] for row in rows))
        self.assertNotEqual(chat("哪个套餐便宜")[0]["topic"], "速度与选线")

    def test_sufficient_quota_during_staff_investigation_is_not_a_renewal_request(self):
        request = staff(100, "请打开客户端截图看看")
        failure = "打不开什么都打不开我的流量还有六十几天呢剩余流量也充足这次续费之后就经常"
        rows = replay_session([request, user(1000, failure), user(660000, failure)], RULES)
        self.assertEqual([row["outcome"] for row in rows], ["paused", "handoff"])
        self.assertEqual(rows[-1]["topic"], "网络复查")
        self.assertFalse(chat(failure)[0]["handoff"])
        other, = replay_session([request, user(660000, "剩余流量在哪里查看")], RULES)
        self.assertFalse(other["handoff"])
