"""Synthetic turns for cooldown, network comparisons and subscription updates."""

import unittest

from replay import replay_session
from tests.test_replay import user


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], {})


class NetworkFollowupTests(unittest.TestCase):
    def test_opening_burst_does_not_count_as_failed_advice(self):
        for first, report in (
            ("连接不上", "还是连不上"), ("连接不上", "还是连接不上"),
            ("很卡", "用那个节点都很卡"), ("很卡", "全部节点都很卡"),
        ):
            with self.subTest(report=report):
                one, = chat(first, report, gap=400)
                self.assertEqual(one["outcome"], "answered")
                self.assertTrue(chat(first, report)[-1]["handoff"])
        self.assertTrue(chat("网速慢", "换了节点还是很卡", gap=400)[0]["handoff"])
        self.assertTrue(chat("连接不上", "换过热点", "还是连接不上", gap=400)[0]["handoff"])

    def test_attempted_remedy_survives_duplicate_cooldown(self):
        for report in ("按你说的做了还是连接不上", "我照做了，还是连接不上", "试过了还是连不上"):
            for gap in (15000, 121000):
                with self.subTest(report=report, gap=gap):
                    last = chat("您好 连接不上", report, gap=gap)[-1]
                    self.assertTrue(last["handoff"])
                    self.assertFalse(last["repeat"])
        for report in ("用那个节点都很卡", "试过多个节点了都很卡", "换了节点还是很卡", "我试过了，速度很慢"):
            with self.subTest(report=report):
                self.assertTrue(chat("网速很卡", report)[-1]["handoff"])

    def test_hypothetical_declined_and_recovered_are_not_failed_tests(self):
        for report in ("还没换，还是连不上", "我没换过网络，连接不上", "没重启，连接不上",
                       "还没更新订阅，连接不上", "换了会不会连接不上", "我没照做还是连不上",
                       "如果按你说的做了还是连接不上怎么办"):
            with self.subTest(report=report):
                self.assertFalse(chat("连接不上", report)[-1]["handoff"])
        self.assertIsNone(chat("连接不上", "换过了还是连不上，现在正常了")[-1]["reply"])
        for report in ("那个节点很卡", "如果用那个节点都很卡怎么办", "还没换节点还是很卡"):
            self.assertFalse(chat("网速很卡", report)[-1]["handoff"])

    def test_network_timeout_and_comparison(self):
        for report in ("timeout", "显示 Timeout", "超时", "节点超时"):
            with self.subTest(report=report):
                _, detail, result = chat("连接不上", report, "两边都timeout")
                self.assertEqual(detail["topic"], "网络对照结果")
                self.assertIn("热点", detail["reply"])
                self.assertTrue(result["handoff"])
        self.assertTrue(chat("连接不上", "timeout", "手机热点也超时")[-1]["handoff"])
        self.assertFalse(chat("连接不上", "timeout", "如果两边都超时怎么办")[-1]["handoff"])

    def test_device_keyword_does_not_reset_subscription_error(self):
        history = [user(0, "为什么订阅不了了"), user(69000, "Windows也不行"), user(117000, "更新订阅都更新不了")]
        for rules in ({}, {"Windows|windows": "安装教程"}):
            with self.subTest(rules=rules):
                rows = replay_session(history, rules)
                self.assertEqual([r["topic"] for r in rows], ["导入失败", "设备对比", "导入状态核对"])
                self.assertTrue(all(r["outcome"] == "answered" for r in rows))
                self.assertIn("错误文字", rows[-1]["reply"])
                self.assertIn("请勿发送", rows[-1]["reply"])
        self.assertEqual(chat("更新订阅都更新不了")[0]["topic"], "导入状态核对")

    def test_distinguish_update_timeout_from_node_timeout_and_confirmed_failure(self):
        rows = chat("导入失败", "更新订阅都更新不了", "timeout", "手机热点也超时")
        self.assertEqual([r["topic"] for r in rows], ["导入失败", "导入状态核对", "热点导入", "导入复查"])
        self.assertTrue(rows[-1]["handoff"])
        self.assertEqual(chat("导入失败", "节点超时")[-1]["topic"], "网络对照结果")
        self.assertEqual(chat("连接不上", "更新订阅超时")[-1]["topic"], "热点导入")
        for report in ("电脑和手机订阅都更新不了", "两个设备都更新不了", "手机电脑都更新不了订阅"):
            self.assertTrue(chat("导入失败", report)[-1]["handoff"])
        self.assertFalse(chat("导入失败", "如果电脑和手机都更新不了怎么办")[-1]["handoff"])
