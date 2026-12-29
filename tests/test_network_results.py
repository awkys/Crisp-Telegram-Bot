"""Synthetic customer reports after a connection or speed check."""

import unittest

from network_followup import network_followup
from replay import replay_session
from support import Reply, compact
from tests.test_replay import user


RULES = {"卡": "测速说明", "全局": "模式设置说明"}


def replay(*parts, interval=5000, rules=RULES):
    return replay_session([user(i * interval, part) for i, part in enumerate(parts)], rules)


class NetworkResultTests(unittest.TestCase):
    def test_failure_after_network_advice_never_disappears_into_cooldown(self):
        for first, second, tried in (
            ("无法使用", "还是无法使用", False),
            ("节点用不了", "怎么弄都没有用，经常这样，实在太不稳定了", True),
            ("网好卡", "一样卡得不行现在", False),
            ("网好卡", "网速还是很慢", False),
        ):
            pair = (first, second)
            for rules in (RULES, {}):
                for interval in (300, 5000):
                    with self.subTest(pair=pair, interval=interval, rules=rules):
                        rows = replay(*pair, interval=interval, rules=rules)
                        if interval == 300 and not tried:
                            self.assertEqual(len(rows), 1)
                            self.assertEqual(rows[0]["outcome"], "answered")
                            self.assertEqual(rows[0]["reply"], replay(first, rules=rules)[0]["reply"])
                            continue
                        self.assertEqual(rows[-1]["outcome"], "handoff")
                        self.assertFalse(rows[-1]["repeat"])
                        self.assertNotIn("更新订阅", rows[-1]["reply"])

    def test_mode_comparison_overrides_the_generic_mode_tutorial(self):
        for comparison in ("无论是全局还是规则都很差网络", "全局和规则都试过了，还是很慢",
                           "规则模式和全局模式都不稳定"):
            for interval in (300, 5000):
                with self.subTest(comparison=comparison, interval=interval):
                    rows = replay("网很差，怎么回事", comparison, "全局也试过", "都很差网络", interval=interval)
                    self.assertEqual(sum(r["handoff"] for r in rows), 1)
                    self.assertNotIn("模式设置说明", [r["reply"] for r in rows])
                    self.assertFalse(any(r["repeat"] for r in rows))
                    if interval == 5000:
                        self.assertEqual([r["outcome"] for r in rows], ["answered", "handoff", "paused", "paused"])

    def test_completed_mode_change_without_result_requests_one_clarification(self):
        for attempt in ("全局也试过", "我试过规则模式了"):
            with self.subTest(attempt=attempt):
                _, check, final = replay("网很差", attempt, "都很差网络")
                self.assertEqual(check["topic"], "排查结果确认")
                self.assertIn("恢复正常", check["reply"])
                self.assertTrue(final["handoff"])

    def test_both_devices_unavailable_asks_which_network_and_accepts_results(self):
        for interval in (300, 5000):
            for detail in ("电脑手机都连不上了", "手机和电脑都无法连接"):
                with self.subTest(detail=detail, interval=interval):
                    answer = replay("节点超时", detail, interval=interval)[-1]
                    self.assertEqual(answer["outcome"], "answered")
                    self.assertIn("同一个 Wi-Fi", answer["reply"])
                    self.assertIn("移动数据", answer["reply"])
                    self.assertNotIn("更新订阅", answer["reply"])
        rows = replay("连不上", "电脑和手机都连不上", "用的是同一个网络", "手机用移动数据也连不上")
        self.assertEqual(rows[2]["topic"], "网络对照结果")
        self.assertTrue(rows[-1]["handoff"])

    def test_no_assumed_failure_without_context_or_after_an_exact_duplicate(self):
        for text in ("还是无法使用", "怎么弄都没用，太不稳定了", "一样卡的不行现在", "都很差网络"):
            with self.subTest(text=text):
                self.assertFalse(replay(text)[0]["handoff"])
                for topic in ("教程位置", "订阅操作", "商店登录", "付款未生效"):
                    self.assertIsNone(network_followup(compact(text), topic, Reply("未匹配", None)))
        self.assertTrue(replay("无法使用", "无法使用")[-1]["repeat"])
        self.assertFalse(replay("无法使用", "无法使用", interval=100)[0]["handoff"])

    def test_no_escalation_for_hypotheses_settings_questions_or_success(self):
        for text in (
            "要是还是无法使用怎么办", "尚未测试，还是无法使用", "还是无法使用吗？",
            "全局还是规则好", "如果两种模式都很慢怎么办", "全局和规则都很差吗？",
            "还没试过全局", "全局也试过，现在好了", "全局和规则都很慢，后来恢复正常了",
            "手机网络还是很差，但电脑正常", "电脑手机都连不上吗", "手机流量也连不上吗",
            "银行卡还是无法使用", "购物卡怎么弄都没用", "怎么弄都没用，申请退款", "验证码123456",
        ):
            with self.subTest(text=text):
                self.assertIsNone(network_followup(compact(text), "排查结果确认", Reply("连接故障", "旧建议")))
