"""Recent unanswered network turns, including merged messages and handoff boundaries."""

import unittest

from network_followup import network_followup
from replay import replay_session
from support import Reply, compact
from tests.test_replay import user


RULES = {"全局": "通用模式说明", "节点": "常规选线建议", "网页": "网站地址"}
RECONNECT = "这个每次重连的时候都要连一下，这个是怎么回事呢？很奇怪，然后一会儿就好了"
MOBILE = "手机上用的时候"
GLOBAL = "节点用全局访问全部显示异常，能优化一下节点吗"
PAGE = "根据网页提示，根本就没办法使用"


class NetworkReviewTests(unittest.TestCase):
    def test_recurring_reconnect_is_not_a_resolution_or_another_handoff(self):
        rows = replay_session([user(0, "这用德国的全局也是这样啊"),
                               user(40000, RECONNECT), user(610000, RECONNECT)], RULES)
        self.assertEqual([r["outcome"] for r in rows], ["handoff", "paused", "answered"])
        self.assertEqual(rows[-1]["topic"], "网络变化")
        self.assertIn("仍显示已连接", rows[-1]["reply"])
        self.assertIn("某个应用", rows[-1]["reply"])
        self.assertNotIn("换节点", rows[-1]["reply"])

    def test_mobile_detail_keeps_network_scope_with_and_without_merging(self):
        for report in (GLOBAL, GLOBAL.replace("异常", "超时"), GLOBAL.replace("异常", "error")):
            first, follow, repeated = replay_session(
                [user(0, report), user(60000, MOBILE), user(70000, MOBILE)], RULES)
            self.assertEqual(first["topic"], "连接故障")
            self.assertEqual(follow["topic"], "客户端截图")
            self.assertIn("手机上的客户端", follow["reply"])
            self.assertIn("遮挡", follow["reply"])
            self.assertTrue(repeated["repeat"])
            merged, = replay_session([user(0, report), user(300, MOBILE)], RULES)
            self.assertEqual(merged["reply"], follow["reply"])
        expired = replay_session([user(0, GLOBAL), user(610000, MOBILE)], RULES)
        self.assertNotEqual(expired[-1]["topic"], "客户端截图")

    def test_incomplete_web_instructions_call_for_the_current_step(self):
        for report in (PAGE, "按照网站上的说明操作了，还是无法使用"):
            row, = replay_session([user(0, report)], RULES)
            self.assertEqual(row["topic"], "问题澄清")
            self.assertIn("做到哪一步", row["reply"])
            self.assertIn("遮挡", row["reply"])
            self.assertNotIn("https://", row["reply"])

    def test_unrelated_or_protected_messages_do_not_start_network_diagnostics(self):
        for name, previous in (
            (MOBILE, None), (MOBILE, "商店登录"), (MOBILE, "教程位置"),
            ("电脑上用的时候", "连接故障"), ("手机上用的时候已经正常了", "连接故障"),
            ("重连一次就好了，谢谢", "网络中断"), ("如果每次重连都要等一下，然后一会儿就好了", None),
            ("网页打不开", None), ("按照网站的说明支付了，还是无法使用", None),
            (PAGE + "，转人工", None), (PAGE + "，验证码123456", "连接故障"),
        ):
            with self.subTest(name=name, previous=previous):
                self.assertIsNone(network_followup(compact(name), previous, Reply("未匹配", None)))
