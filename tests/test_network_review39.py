"""Synthetic replays of repeated connection, timeout and update questions."""

import unittest

from tests.test_replay import replay_session, user


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], {})


UPDATE = ("为什么订阅不了了", "Windows也不行", "更新订阅都更新不了")
TIMEOUT = ("连接不上", "timeout")


class NetworkReviewTests(unittest.TestCase):
    def test_device_follow_up_does_not_reopen_checklist_at_two_minutes(self):
        for contact in ("iOS", "mac@example.invalid iOS"):
            for gap in (15000, 130000):
                with self.subTest(gap=gap, contact=contact):
                    rows = chat("连接不上", contact, *["连接不上"] * 4, gap=gap)
                    self.assertIn("连接状态", rows[2]["reply"])
                    self.assertIn("iOS", rows[2]["summary"])
                    self.assertNotIn("macOS", rows[2]["summary"])
                    self.assertTrue(all(r["repeat"] and not r["handoff"] for r in rows[3:]))
        for state in ("没有提示", "卡在连接中", "一直显示正在连接", "无法连接到服务器"):
            rows = chat("连接不上", "iOS", "连接不上", state, "试过多个节点还是连接不上")
            self.assertEqual(rows[-2]["topic"], "连接加载")
            self.assertTrue(rows[-1]["handoff"])
        other = chat("连接不上", "iOS", "连接不上", "提示连接超时", "网站密码忘了")
        self.assertEqual([r["topic"] for r in other[-2:]], ["网络对照结果", "网站密码"])

    def test_same_question_waits_for_answer_without_extending_window(self):
        for parts in (TIMEOUT, UPDATE, UPDATE + ("timeout",)):
            with self.subTest(parts=parts):
                rows = chat(*parts, *[parts[-1]] * 3, gap=130000)
                self.assertTrue(all(r["repeat"] for r in rows[-3:]))
        rows = replay_session([
            user(0, "连接不上"), user(5000, "timeout"), user(604999, "timeout"), user(605000, "timeout")
        ], {}, delay=0)
        self.assertTrue(rows[2]["repeat"])
        self.assertFalse(rows[3]["repeat"])
        self.assertFalse(chat(*TIMEOUT, "好了", "连接不上")[-1]["repeat"])

    def test_update_failure_uses_the_reported_error(self):
        last = chat(*UPDATE, "提示订阅无效", "重新导入后还是提示订阅无效")
        self.assertIn("最新订阅", last[-2]["reply"])
        self.assertEqual(last[-1]["topic"], "导入复查")
        self.assertTrue(last[-1]["handoff"])
        for label in ("点击没反应", "点了更新没反应"):
            self.assertIn("最后更新", chat(*UPDATE, label)[-1]["reply"])
        self.assertEqual(chat(*UPDATE, "更新失败")[-1]["topic"], "热点导入")
        for failure in ("换手机热点也更新不了", "两边都更新失败", "两个网络都timeout"):
            row = chat(*UPDATE, failure)[-1]
            self.assertTrue(row["handoff"])
            self.assertEqual(row["topic"], "导入复查")
        for query in ("如果换手机热点也更新不了怎么办", "还没换热点，更新不了", "换热点更新失败，现在好了"):
            self.assertFalse(chat(*UPDATE, query)[-1]["handoff"])

    def test_single_burst_is_not_automatically_a_failed_comparison(self):
        for subject in ("都超时", "所有节点都超时", "都timeout"):
            row, = chat(*TIMEOUT, subject, gap=500)
            self.assertEqual(row["outcome"], "answered")
        for report in ("Wi-Fi和流量都timeout", "热点跟wifi都是Timeout", "换热点还是timeout"):
            for gap in (500, 15000):
                row = chat(*TIMEOUT, report, gap=gap)[-1]
                self.assertTrue(row["handoff"], (report, gap))
        self.assertTrue(chat(*TIMEOUT, "WiFi和流量都超时，能处理吗")[-1]["handoff"])
        self.assertTrue(chat(*TIMEOUT, "两种网络都超时，是不是节点问题")[-1]["handoff"])

    def test_network_questions_denials_and_recovery(self):
        for query in ("如果两个网络都超时怎么办", "会不会WiFi和热点都不行", "Wi-Fi和流量都超时吗？",
                      "是不是两个网络都超时", "我没说两个网络都超时", "并不是两个网络都超时",
                      "如果WiFi和流量都timeout怎么办", "我还没试，WiFi和热点都timeout怎么办"):
            self.assertFalse(chat(*TIMEOUT, query)[-1]["handoff"], query)
        for report in ("WiFi和热点都超时了，重启后就恢复了", "试了WiFi和流量都timeout，后来好了"):
            self.assertEqual(chat(*TIMEOUT, report)[-1]["outcome"], "handled")
